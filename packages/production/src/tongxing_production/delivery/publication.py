"""Hosting publisher with remote generation-fenced lease and immutable live baseline.

All publishers for a site must use the same bucket/object lease. A crash leaves
it held for explicit reconciliation; elapsed time never authorizes stealing it.
External Firebase console publishers cannot be fenced by a GCS lease, so live
version is checked again before and after deployment.
"""
from __future__ import annotations
import argparse
import hashlib
import http.client
import inspect
from contextvars import ContextVar
import fcntl
import os
import socket
import threading
import time
from contextlib import contextmanager
import json
import re
from pathlib import Path
from urllib.parse import quote
from datetime import datetime, timezone

from . import backend as _delivery
from . import contract
from . import hosting_incremental


def atomic_json(path, value):
    return _delivery.current().core.atomic_json(path, value)


@contextmanager
def publisher_lock(snapshot):
    """Local process lock complements the remote lease; crashes release only this lock."""
    with (Path(snapshot) / 'hosting-publisher.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Publisher is still running; wait for completion before reconciliation') from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


class PublisherProgress:
    """Operational progress only; never substitutes for the deployment receipt."""
    def __init__(self, snapshot, attempt_id):
        self.path = Path(snapshot) / 'hosting-publisher-progress.json'
        self.started = time.monotonic()
        self.state = {'schemaVersion': 'sermon-hosting-publisher-progress-v1',
                      'attemptId': attempt_id, 'pid': os.getpid(), 'hostname': socket.gethostname(),
                      'startedAt': datetime.now(timezone.utc).isoformat()}
        self.lock = threading.Lock()

    def update(self, phase, **fields):
        with self.lock:
            self.state.update(phase=phase, heartbeatAt=datetime.now(timezone.utc).isoformat(),
                              elapsedSeconds=round(time.monotonic() - self.started, 3), **fields)
            atomic_json(self.path, self.state)

    @contextmanager
    def heartbeat(self, interval, phase='deploying'):
        stop = threading.Event()
        errors = []
        def beat():
            while not stop.wait(interval):
                try:
                    self.update(phase)
                except BaseException as exc:
                    errors.append(exc)
                    return
        worker = threading.Thread(target=beat, daemon=True)
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join()
        if errors:
            raise errors[0]


def authenticated_transport():
    """An ADC-authorised request(method, url, ...) from the host's Hosting adapter."""
    return _delivery.current().hosting.authorized_request()


# Hosting serves a new version through its CDN a little after the deploy returns: on
# 2026-10-13 a file 404'd 3.5 s after an asset deploy and the v4 catalog read back stale,
# leaving a deployment that had succeeded marked outcome_unknown. Read-only checks of a
# fresh deployment are therefore repeated until they pass or this deadline passes.
PROPAGATION_TIMEOUT_SECONDS = 120.0
PROPAGATION_INTERVAL_SECONDS = 5.0

# firebase-tools uploads the snapshot with 200 concurrent uploads by default
# (lib/deploy/hosting/deploy.js). Every in-flight upload holds the raw bytes plus its
# gzip-encoded body, the largest media file in the weekly snapshot is ~88 MB, and the
# failed uploads retry up to 5 times, so the default peaks well above the free memory of a
# 36 GiB laptop: on 2026-11-15 that node process was charged ~305 GB of resident pages and
# the 07:43:13 jetsam killed 1085 processes, which is the macOS "out of application memory"
# dialog. The CLI reads FIREBASE_HOSTING_UPLOAD_CONCURRENCY, so bound it here rather than
# changing the recorded argv; 4 uploads hold at most a few hundred MB.
HOSTING_UPLOAD_CONCURRENCY = 4


def hosting_upload_environment(environ=None):
    """The firebase CLI environment with a bounded Hosting upload concurrency."""
    environ = os.environ if environ is None else environ
    return {**environ, 'FIREBASE_HOSTING_UPLOAD_CONCURRENCY': str(HOSTING_UPLOAD_CONCURRENCY)}


_READ_DEADLINE = ContextVar('hosting_read_deadline', default=None)


class PublicationVersionChanged(ValueError):
    """A competing version cannot become this attempt's publication evidence."""


def remaining_read_timeout(maximum):
    budget = _READ_DEADLINE.get()
    if budget is None:
        return maximum
    deadline, clock = budget
    remaining = deadline - clock()
    if remaining <= 0:
        raise TimeoutError('Hosting propagation deadline expired')
    return min(maximum, remaining)


def _read_with_budget(read, *args):
    # Production transports accept timeout. Legacy injected readers may not; their
    # result still must complete before the outer deadline to be accepted.
    timeout = remaining_read_timeout(60)
    if _READ_DEADLINE.get() is not None:
        parameters = inspect.signature(read).parameters.values()
        if any(p.name == 'timeout' or p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters):
            return read(*args, timeout=timeout)
    return read(*args)


def await_propagation(check, *, timeout=None, interval=None, sleep=None, clock=None):
    """Retry reads only within one deadline, including completed-result validation."""
    timeout = PROPAGATION_TIMEOUT_SECONDS if timeout is None else timeout
    interval = PROPAGATION_INTERVAL_SECONDS if interval is None else interval
    sleep = time.sleep if sleep is None else sleep
    clock = time.monotonic if clock is None else clock
    contract.require(timeout > 0 and interval > 0, 'Propagation timeout and interval must be positive')
    deadline = clock() + timeout
    token = _READ_DEADLINE.set((deadline, clock))
    try:
        while True:
            remaining_read_timeout(timeout)
            try:
                result = check()
                remaining_read_timeout(timeout)  # Never accept success completed after expiry.
                return result
            except PublicationVersionChanged:
                raise
            except (ValueError, OSError, http.client.HTTPException):
                if clock() + interval >= deadline:
                    raise
                sleep(interval)
    finally:
        _READ_DEADLINE.reset(token)


def live_version(request, site):
    result = _read_with_budget(request, 'GET', 'https://firebasehosting.googleapis.com/v1beta1/sites/' + quote(site, safe='') + '/channels/live')
    # Site release lists include preview channels; Channel.release is the actual live head.
    name = result.get('release', {}).get('version', {}).get('name')
    contract.require(isinstance(name, str) and name.startswith('sites/' + site + '/versions/'), 'Live Hosting version unavailable')
    return name


def public_catalog(reader, origin):
    status, data = _read_with_budget(reader, origin + '/multilingual-v3.json')
    contract.require(status == 200, 'Live catalog cannot be read')
    return hashlib.sha256(data).hexdigest()


def public_catalog_v4(reader, origin):
    """Live v4 catalog hash, or None while the site has never published one."""
    from urllib.error import HTTPError
    try:
        status, data = _read_with_budget(reader, origin + '/multilingual-v4.json')
    except HTTPError as error:
        status, data = error.code, b''
    if status == 404:
        return None
    contract.require(status == 200, 'Live v4 catalog cannot be read')
    return hashlib.sha256(data).hexdigest()


def public_catalog_v5(reader, origin):
    """Live v5 catalog hash, or None while the site has never published one."""
    from urllib.error import HTTPError
    try:
        status, data = _read_with_budget(reader, origin + '/multilingual-v5.json')
    except HTTPError as error:
        status, data = error.code, b''
    if status == 404:
        return None
    contract.require(status == 200, 'Live v5 catalog cannot be read')
    return hashlib.sha256(data).hexdigest()


def deployed_version(result_path, *, site, baseline_version):
    """Parse firebase-tools deploy --json's own single-site version receipt.

    firebase-tools 15.30.2 lib/deploy/index.js returns {hosting: versionName}
    (an array for multiple sites); lib/command.js wraps it in status/result.
    The real CLI names the version with its project, as
    projects/<project number>/sites/<site>/versions/<id> (Dev deploy, 2026-10-14);
    the project segment is dropped so the result compares with the Hosting API's
    sites/<site>/versions/<id> live head.
    Injected subprocess runners must write this same JSON to their stdout file.
    An observed live head is never evidence of which version this command made.
    """
    try:
        receipt = json.loads(Path(result_path).read_text())
    except (OSError, ValueError) as error:
        raise ValueError('Deployment version receipt unavailable; explicit reconciliation required') from error
    contract.require(isinstance(receipt, dict) and receipt.get('status') == 'success'
                     and isinstance(receipt.get('result'), dict), 'Invalid deployment version receipt')
    version = receipt['result'].get('hosting')
    if isinstance(version, list):
        contract.require(len(version) == 1, 'Exactly one deployed Hosting version required')
        version = version[0]
    project = re.match(r'projects/([^/\s]+)/(?=sites/)', version) if isinstance(version, str) else None
    if project:
        version = version[project.end():]
    prefix = 'sites/' + site + '/versions/'
    contract.require(isinstance(version, str) and version.startswith(prefix)
                     and bool(version[len(prefix):]) and '/' not in version[len(prefix):]
                     and not any(character.isspace() for character in version)
                     and version != baseline_version, 'Deployment version receipt differs from intended site or baseline')
    return version


PROPAGATION_STATE_SCHEMA = 'sermon-hosting-version-propagation-v1'
PROPAGATION_STATE_SCHEMA_V2 = 'sermon-hosting-version-propagation-v2'
CLI_METHOD = 'firebase_cli'
DEPLOY_METHODS = ('auto', 'incremental', 'cli')
EVIDENCE_FILES = {'firebase_cli': 'hosting-deploy-result.json', hosting_incremental.METHOD: 'incremental-publish.json'}


def _evidence_version(snapshot, attempt):
    """The version this attempt's own deployment receipt names, checked against the attempt."""
    method = attempt.get('deployMethod', CLI_METHOD)
    contract.require(method in EVIDENCE_FILES, 'Unknown recorded deployment method')
    path = Path(snapshot) / EVIDENCE_FILES[method]
    baseline = attempt['baselineVersion']
    site = attempt['intent']['site']
    if method == hosting_incremental.METHOD:
        return hosting_incremental.receipt_version(path, site=site, baseline_version=baseline)
    return deployed_version(path, site=site, baseline_version=baseline)


def _plan_deployment(snapshot, request, intent, baseline_version, method, ignore=None):
    """Pick the route before anything is mutated: (incremental plan or None, fallback reason)."""
    if method == 'cli':
        return None, 'cli requested'
    try:
        cached = json.loads((Path(snapshot) / 'baseline-receipt.json').read_text())
    except (OSError, ValueError):
        cached = None
    if not isinstance(cached, dict) or any(cached.get(key) != intent.get(key) for key in ('project', 'site', 'origin')):
        cached = None
    try:
        return hosting_incremental.plan(request, site=intent['site'], public=Path(snapshot) / 'public',
                                        baseline_version=baseline_version, ignore=ignore, verified_baseline=cached), None
    except hosting_incremental.NotIncremental as reason:
        contract.require(method == 'auto', 'Incremental publication refused: ' + str(reason))
        return None, str(reason)
    except Exception as error:  # a transport or API problem: the CLI reports it in its own log
        contract.require(method == 'auto', 'Incremental publication could not plan: ' + str(error))
        return None, type(error).__name__ + ': ' + str(error)[:300]


def _persist_attempt(path, attempt):
    atomic_json(path, attempt)
    # The observed flag must survive a crash before any retry/reconciliation.
    fd = os.open(Path(path).parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _propagation_state(snapshot, attempt):
    if 'versionPropagation' not in attempt:
        return None  # Legacy attempts retain strict live-head matching.
    state = attempt['versionPropagation']
    snapshot = Path(snapshot)
    if isinstance(state, dict) and state.get('schemaVersion') == PROPAGATION_STATE_SCHEMA:
        # v1 predates the incremental route and can only name a firebase CLI receipt.
        receipt = snapshot / EVIDENCE_FILES[CLI_METHOD]
        contract.require(set(state) == {
            'schemaVersion', 'attemptId', 'baselineVersion', 'ownedVersion',
            'cliReceiptSha256', 'ownedVersionObserved'}
            and state['attemptId'] == attempt['attemptId']
            and state['baselineVersion'] == attempt['baselineVersion']
            and state['ownedVersion'] == attempt['newVersion']
            and type(state['ownedVersionObserved']) is bool,
            'Invalid persisted Hosting propagation state')
        contract.require(hashlib.sha256(receipt.read_bytes()).hexdigest() == state['cliReceiptSha256']
            and deployed_version(receipt, site=attempt['intent']['site'],
                                 baseline_version=attempt['baselineVersion']) == state['ownedVersion'],
            'Propagation state differs from CLI deployment receipt')
        return state
    contract.require(type(state) is dict and set(state) == {
        'schemaVersion', 'attemptId', 'baselineVersion', 'ownedVersion',
        'deployMethod', 'evidenceFile', 'evidenceSha256', 'ownedVersionObserved'}
        and state['schemaVersion'] == PROPAGATION_STATE_SCHEMA_V2
        and state['attemptId'] == attempt['attemptId']
        and state['baselineVersion'] == attempt['baselineVersion']
        and state['ownedVersion'] == attempt['newVersion']
        and state['deployMethod'] == attempt.get('deployMethod')
        and state['evidenceFile'] == EVIDENCE_FILES.get(state['deployMethod'])
        and type(state['ownedVersionObserved']) is bool,
        'Invalid persisted Hosting propagation state')
    evidence = snapshot / state['evidenceFile']
    contract.require(hashlib.sha256(evidence.read_bytes()).hexdigest() == state['evidenceSha256']
        and _evidence_version(snapshot, attempt) == state['ownedVersion'],
        'Propagation state differs from the deployment receipt')
    return state


def _observe_owned_version(request, attempt, path, state):
    version = live_version(request, attempt['intent']['site'])
    if state is not None and version == attempt['baselineVersion'] and not state['ownedVersionObserved']:
        raise ValueError('Deployed Hosting version has not propagated')
    if version != attempt['newVersion']:
        raise PublicationVersionChanged('Live Hosting version differs from deployment receipt')
    if state is not None and not state['ownedVersionObserved']:
        state['ownedVersionObserved'] = True
        _persist_attempt(path, attempt)
    return version


def publish(snapshot, *, intent, routes, baseline_version, baseline_catalog_sha,
            lease_bucket, request, reader, run=None, heartbeat_interval=5,
            baseline_catalog_v4_sha=None, baseline_catalog_v5_sha=None,
            allow_pending_replacements=(), method='auto'):
    """``baseline_catalog_v4_sha`` is the live v4 catalog the snapshot was built on (None: none yet).
    ``run`` defaults to the host's firebase CLI runner.

    ``method`` selects how the snapshot reaches Hosting: 'auto' (the default) clones the live
    version and uploads only the changed files, and falls back to ``firebase deploy`` when the
    snapshot needs a whole-site deploy (files removed, nothing to clone, or 'cli' requested);
    'incremental' and 'cli' pin one route for tests and recovery."""
    contract.require(heartbeat_interval > 0, 'Heartbeat interval must be positive')
    contract.require(method in DEPLOY_METHODS, 'Unknown deployment method: ' + str(method))
    run = _delivery.current().hosting.run if run is None else run
    with publisher_lock(snapshot):
        return _publish(snapshot, intent=intent, routes=routes, baseline_version=baseline_version,
                        baseline_catalog_sha=baseline_catalog_sha, lease_bucket=lease_bucket,
                        request=request, reader=reader, run=run, heartbeat_interval=heartbeat_interval,
                        baseline_catalog_v4_sha=baseline_catalog_v4_sha,
                        baseline_catalog_v5_sha=baseline_catalog_v5_sha,
                        allow_pending_replacements=tuple(allow_pending_replacements), method=method)


def _publish(snapshot, *, intent, routes, baseline_version, baseline_catalog_sha,
             lease_bucket, request, reader, run, heartbeat_interval, baseline_catalog_v4_sha,
             baseline_catalog_v5_sha, allow_pending_replacements=(), method='auto'):
    snapshot = Path(snapshot)
    contract.validate_intent(intent, routes)
    if allow_pending_replacements:
        contract.validate_catalog_snapshot(snapshot, allow_pending_replacements=frozenset(allow_pending_replacements))
    else:
        contract.validate_catalog_snapshot(snapshot)
    report = json.loads((snapshot / 'seal-report.json').read_text())
    receipt_path = snapshot / 'deployment-attempt-v2.json'
    contract.require(not receipt_path.exists(), 'Existing attempt requires reconciliation; never retry an unknown deployment')
    attempt = contract.new_attempt(intent, catalog_sha=report['catalogSha256'],
                                   assets_sha=contract.sha(report['files']), baseline_version=baseline_version)
    lease = _delivery.current().hosting.lease(request, lease_bucket, intent['site'])
    attempt['leaseGeneration'] = lease.acquire({'attemptId': attempt['attemptId'], 'intent': intent, 'baselineVersion': baseline_version})
    attempt['leaseBucket'] = lease_bucket
    atomic_json(receipt_path, attempt)
    deploying = False
    progress = PublisherProgress(snapshot, attempt['attemptId'])
    try:
        progress.update('checking_baseline')
        contract.require(live_version(request, intent['site']) == baseline_version, 'Live version changed; rebuild against current snapshot')
        contract.require(public_catalog(reader, intent['origin']) == baseline_catalog_sha, 'Live catalog changed; rebuild against current snapshot')
        contract.require(public_catalog_v4(reader, intent['origin']) == baseline_catalog_v4_sha, 'Live v4 catalog changed; rebuild against current snapshot')
        if baseline_catalog_v5_sha is not None or report.get('catalogV5Sha256') is not None:
            contract.require(public_catalog_v5(reader, intent['origin']) == baseline_catalog_v5_sha,
                             'Live v5 catalog changed; rebuild against current snapshot')
        # Preserve the candidate hosting headers/rewrites, bind its public root and exact site.
        config_path = snapshot / 'firebase.json'
        config = json.loads(config_path.read_text()) if config_path.exists() else {'hosting': {}}
        contract.require(isinstance(config.get('hosting'), dict), 'Exactly one Hosting configuration required')
        config['hosting'].pop('target', None)
        config['hosting'].update(site=intent['site'], public=str((snapshot / 'public').resolve()))
        bound_config = snapshot / 'firebase-bound.json'
        atomic_json(bound_config, config)
        lease.check()
        contract.require(live_version(request, intent['site']) == baseline_version, 'Concurrent publication detected')
        # Planning is read-only: a snapshot the REST route cannot express falls back to the CLI
        # here, before any remote mutation, so the attempt never records an unknown it did not make.
        progress.update('planning')
        with progress.heartbeat(heartbeat_interval, phase='planning'):
            incremental, fallback = _plan_deployment(snapshot, request, intent, baseline_version, method,
                                                      config['hosting'].get('ignore'))
        attempt['deployMethod'] = hosting_incremental.METHOD if incremental else CLI_METHOD
        if fallback:
            attempt['methodFallback'] = fallback
        atomic_json(receipt_path, attempt)
        attempt['status'] = 'outcome_unknown'
        atomic_json(receipt_path, attempt)
        progress.update('deploying')
        deploying = True
        result_path = snapshot / 'hosting-deploy-result.json'
        incremental_path = snapshot / 'incremental-publish.json'
        with progress.heartbeat(heartbeat_interval), (snapshot / 'hosting-publish.log').open('w') as log:
            if incremental:
                hosting_incremental.deploy(request, plan=incremental, out=incremental_path)
            else:
                with result_path.open('w') as output:
                    run(['firebase', 'deploy', '--only', 'hosting', '--project', intent['project'], '--config', str(bound_config.resolve()), '--non-interactive', '--json'],
                        cwd=snapshot, check=True, stdout=output, stderr=log, timeout=3600,
                        env=hosting_upload_environment())
        if incremental:
            attempt['newVersion'] = hosting_incremental.receipt_version(
                incremental_path, site=intent['site'], baseline_version=baseline_version)
            # v2 binds the version to the incremental receipt; the CLI route keeps writing v1 so
            # every attempt recorded before the incremental default reconciles unchanged.
            attempt['versionPropagation'] = {
                'schemaVersion': PROPAGATION_STATE_SCHEMA_V2, 'attemptId': attempt['attemptId'],
                'baselineVersion': baseline_version, 'ownedVersion': attempt['newVersion'],
                'deployMethod': hosting_incremental.METHOD, 'evidenceFile': incremental_path.name,
                'evidenceSha256': hashlib.sha256(incremental_path.read_bytes()).hexdigest(),
                'ownedVersionObserved': False}
        else:
            attempt['newVersion'] = deployed_version(result_path, site=intent['site'],
                                                     baseline_version=baseline_version)
            attempt['versionPropagation'] = {
                'schemaVersion': PROPAGATION_STATE_SCHEMA, 'attemptId': attempt['attemptId'],
                'baselineVersion': baseline_version, 'ownedVersion': attempt['newVersion'],
                'cliReceiptSha256': hashlib.sha256(result_path.read_bytes()).hexdigest(),
                'ownedVersionObserved': False}
        _persist_attempt(receipt_path, attempt)
        progress.update('verifying_readback')
        lease.check()

        state = _propagation_state(snapshot, attempt)

        def readback():
            version = _observe_owned_version(request, attempt, receipt_path, state)
            contract.require(public_catalog(reader, intent['origin']) == attempt['catalogSha256'], 'Published catalog readback differs')
            contract.require(public_catalog_v4(reader, intent['origin']) == report.get('catalogV4Sha256'), 'Published v4 catalog readback differs')
            if report.get('catalogV5Sha256') is not None:
                contract.require(public_catalog_v5(reader, intent['origin']) == report['catalogV5Sha256'],
                                 'Published v5 catalog readback differs')
            if live_version(request, intent['site']) != attempt['newVersion']:
                raise PublicationVersionChanged('Live Hosting version changed during catalog readback')
            return version
        version = await_propagation(readback)
        attempt.update(newVersion=version, completedAt=datetime.now(timezone.utc).isoformat(), status='deployed')
        _persist_attempt(receipt_path, attempt)
        lease.release()
        progress.update('completed', outcome=attempt['status'])
        return attempt
    except BaseException as exc:
        if not deploying:
            attempt.update(status='rebuild_required', completedAt=datetime.now(timezone.utc).isoformat())
            atomic_json(receipt_path, attempt)
            lease.release()
        # Failure details stay in the existing CLI log, not the public progress record.
        try:
            progress.update('failed', outcome=attempt['status'], errorType=type(exc).__name__)
        except Exception:
            pass  # Progress failure must not replace the original deployment error.
        # Once deployment may have started, retain the remote lease and unknown receipt.
        raise


def reconcile(snapshot, *, request, reader, confirmed_version):
    """Explicitly reconcile an uncertain attempt; never starts another deployment."""
    with publisher_lock(snapshot):
        return _reconcile(snapshot, request=request, reader=reader, confirmed_version=confirmed_version)


def _reconcile(snapshot, *, request, reader, confirmed_version):
    path = Path(snapshot) / 'deployment-attempt-v2.json'
    attempt = json.loads(path.read_text())
    contract.require(attempt['status'] in ('outcome_unknown', 'deployed'), 'Only unknown attempts need reconciliation')
    lease = _delivery.current().hosting.lease(request, attempt['leaseBucket'], attempt['intent']['site'])
    lease.generation = attempt['leaseGeneration']
    if attempt['status'] == 'deployed':
        # Deployment is already verified; only a failed lease release is left to retry.
        try:
            lease.check()
        except ValueError as exc:
            if 'HTTP 404' in str(exc):
                return attempt  # Lease already released.
            raise
        lease.release()
        return attempt
    lease.check()
    contract.require((attempt.get('newVersion') or confirmed_version) == confirmed_version,
                     'Confirmed version differs from recorded deployment version (first observed for legacy attempts)')
    state = _propagation_state(snapshot, attempt)
    if state is None:
        # No historical durable observation flag exists: never infer false.
        observed = live_version(request, attempt['intent']['site'])
        contract.require(observed == confirmed_version and observed != attempt['baselineVersion'],
                         'Explicit confirmed new version differs')
    else:
        observed = confirmed_version
    report = json.loads((Path(snapshot) / 'seal-report.json').read_text())

    def catalogs():
        if state is None:
            if live_version(request, attempt['intent']['site']) != confirmed_version:
                raise PublicationVersionChanged('Live Hosting version changed during reconciliation')
        else:
            _observe_owned_version(request, attempt, path, state)
        contract.require(public_catalog(reader, attempt['intent']['origin']) == attempt['catalogSha256'], 'Remote catalog differs; manual recovery required')
        contract.require(public_catalog_v4(reader, attempt['intent']['origin']) == report.get('catalogV4Sha256'),
                         'Remote v4 catalog differs; manual recovery required')
        if report.get('catalogV5Sha256') is not None:
            contract.require(public_catalog_v5(reader, attempt['intent']['origin']) == report['catalogV5Sha256'],
                             'Remote v5 catalog differs; manual recovery required')
        if live_version(request, attempt['intent']['site']) != confirmed_version:
            raise PublicationVersionChanged('Live Hosting version changed during reconciliation')
    await_propagation(catalogs)
    attempt.update(status='deployed', newVersion=observed, completedAt=datetime.now(timezone.utc).isoformat())
    _persist_attempt(path, attempt)
    lease.release()
    return attempt
