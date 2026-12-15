"""Offline tests for the poster design contract; no release, model or render is used."""
import copy
import json
import sys
import tempfile
from pathlib import Path
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from scripts import tongxing_host  # noqa: F401  binds the production package ports
from tongxing_production.delivery.posters import design

PROMPT = ('CONTENT BRIEF ...\nFIXED POSTER STYLE AND COMPOSITION:\n...\n'
          'Absolutely NO text, letters, scripture inscriptions.\n')
CONTEXT = dict(pageId='page', locale='zh-Hans', title='耶稣为属祂的人盖印',
               sourceIdentitySha256='a' * 64, contentSha256='b' * 64,
               cues={'translation-asr-u0163': '祂给你盖印。',
                     'translation-asr-u0445': '房子会倒，但你很安全，你有标记。',
                     'translation-asr-u0189': '耶稣站在锡安山上。'})


def candidate(cid, tier, term, group, quote, scores):
    return dict(id=cid, concept=cid + ' concept', primarySubject=cid + ' subject',
                supportingElement='', anchorTier=tier, anchorTerm=term,
                evidence=[dict(textGroupId=group, quote=quote, tier=tier)],
                scores=dict(zip(design.SCORE_AXES, scores)))


def valid_design():
    return dict(schemaVersion=design.SCHEMA, pageId='page', title='耶稣为属祂的人盖印',
                sourceIdentitySha256='a' * 64, contentSha256='b' * 64,
                candidates=[
                    candidate('seal', 'title', '印', 'translation-asr-u0163', '祂给你盖印。', [2, 2, 2, 2, 2, 2]),
                    candidate('shelter', 'illustration', '避难所', 'translation-asr-u0445',
                              '房子会倒，但你很安全，你有标记。', [1, 2, 1, 1, 1, 0]),
                    candidate('zion', 'passage', '锡安山', 'translation-asr-u0189', '耶稣站在锡安山上。', [2, 2, 1, 1, 1, 1]),
                ],
                choice=dict(candidateId='seal', why='the title names the seal'),
                artPrompt=PROMPT,
                userChoice=dict(status='confirmed', candidateId='seal', color='dark burgundy'))


class DesignContractTests(unittest.TestCase):
    def validate(self, value=None):
        return design.validate_design(value or valid_design(), CONTEXT)

    def test_valid_design_is_normalized_with_computed_totals(self):
        result = self.validate()
        totals = {row['id']: row['total'] for row in result['candidates']}
        self.assertEqual(totals, {'seal': 12, 'shelter': 6, 'zion': 8})
        self.assertEqual(result['choice']['total'], 12)
        self.assertEqual(result['validation']['chosenTier'], 'title')
        self.assertEqual(result['validation']['warnings'], [])

    def test_illustration_only_subject_is_rejected(self):
        value = valid_design()
        value['choice']['candidateId'] = 'shelter'
        with self.assertRaisesRegex(design.DesignError, 'illustration'):
            self.validate(value)

    def test_anchor_term_must_appear_in_title_or_anchored_quote(self):
        value = valid_design()
        value['candidates'][0]['anchorTerm'] = '龙卷风'
        value['candidates'][0]['evidence'][0]['quote'] = '祂给你盖印。'
        with self.assertRaisesRegex(design.DesignError, 'anchor term'):
            self.validate(value)

    def test_evidence_quote_must_be_the_exact_published_text(self):
        value = valid_design()
        value['candidates'][0]['evidence'][0]['quote'] = '祂给你盖印'
        with self.assertRaisesRegex(design.DesignError, 'exact published text'):
            self.validate(value)

    def test_unknown_evidence_group_is_rejected(self):
        value = valid_design()
        value['candidates'][0]['evidence'][0]['textGroupId'] = 'translation-asr-u9999'
        with self.assertRaisesRegex(design.DesignError, 'not in the published content'):
            self.validate(value)

    def test_lower_score_cannot_win_without_an_override_reason(self):
        value = valid_design()
        value['choice']['candidateId'] = 'zion'
        with self.assertRaisesRegex(design.DesignError, 'highest score'):
            self.validate(value)
        value['choice']['overrideReason'] = 'the user asked for the landscape motif this week'
        self.assertEqual(self.validate(value)['choice']['total'], 8)

    def test_placeholders_and_missing_template_markers_are_rejected(self):
        value = valid_design()
        value['artPrompt'] = PROMPT.replace('CONTENT BRIEF', 'CONTENT BRIEF {{title}}')
        with self.assertRaisesRegex(design.DesignError, 'placeholders'):
            self.validate(value)
        value = valid_design()
        value['artPrompt'] = 'a seal on paper'
        with self.assertRaisesRegex(design.DesignError, 'template'):
            self.validate(value)

    def test_pending_user_choice_is_allowed_but_warned(self):
        value = valid_design()
        value['userChoice'] = dict(status='pending')
        result = self.validate(value)
        self.assertEqual(result['validation']['warnings'], ['user choice is pending'])

    def test_duplicate_ids_and_bad_scores_are_rejected(self):
        value = valid_design()
        value['candidates'][1]['id'] = 'seal'
        with self.assertRaisesRegex(design.DesignError, 'unique'):
            self.validate(value)
        value = valid_design()
        value['candidates'][0]['scores']['directness'] = 3
        with self.assertRaisesRegex(design.DesignError, '0-2'):
            self.validate(value)

    def test_design_cannot_reuse_another_week_binding(self):
        value = valid_design()
        value['contentSha256'] = 'c' * 64
        with self.assertRaisesRegex(design.DesignError, 'contentSha256'):
            self.validate(value)


IDENTITY = dict(series='启示录：耶稣带来的安慰与盼望', scripture='启示录 14 章', speaker='Eric Geiger', date='2026-11-01')
PUBLISHED = dict(CONTEXT, **IDENTITY)


def candidate_file(folder, cues=None, **changes):
    """The context a producer writes before the page is published."""
    value = design.candidate_context(page_id='page', locale='zh-Hans', title=CONTEXT['title'], **IDENTITY,
                                     source_identity_sha256='a' * 64, cues=cues or dict(CONTEXT['cues']))
    value.update(changes)
    path = Path(folder) / 'context.json'
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    return path


def drafted_early(context):
    """A design as the drafter writes it from a pre-publication context."""
    return dict(valid_design(), **IDENTITY, contentBasis=design.CANDIDATE_BASIS, contentSha256=context['contentSha256'])


class DraftedBeforePublicationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def early(self, **cues):
        return design.load_candidate_context(candidate_file(self.folder, dict(CONTEXT['cues'], **cues)), 'page')

    def test_a_candidate_context_binds_its_sentences_and_validates_a_candidate_design(self):
        context = self.early()
        self.assertEqual(context['basis'], design.CANDIDATE_BASIS)
        self.assertEqual(context['contentSha256'], design.cue_text_sha(CONTEXT['cues']))
        result = design.validate_design(drafted_early(context), context)
        self.assertEqual(result['contentBasis'], design.CANDIDATE_BASIS)

    def test_a_context_whose_text_was_edited_is_refused(self):
        path = candidate_file(self.folder)
        value = json.loads(path.read_text(encoding='utf-8'))
        value['cues']['translation-asr-u0163'] = '另一句。'
        path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
        with self.assertRaisesRegex(design.DesignError, 'does not match its hash'):
            design.load_candidate_context(path, 'page')
        with self.assertRaisesRegex(design.DesignError, 'page or locale'):
            design.load_candidate_context(candidate_file(self.folder), 'another-page')

    def test_a_candidate_design_is_not_a_poster_design_until_it_is_rebound(self):
        early = drafted_early(self.early())
        with self.assertRaisesRegex(design.DesignError, 'drafted from other content'):
            design.validate_design(early, PUBLISHED)
        with self.assertRaisesRegex(design.DesignError, 'drafted from other content'):
            design.validate_design(dict(valid_design(), **IDENTITY), self.early())

    def test_rebinding_takes_the_published_sentences_and_lists_the_reworded_ones(self):
        context = self.early(**{'translation-asr-u0445': '房子会倒，但你有印记。'})
        early = design.validate_design(drafted_early(context) | {'candidates': [
            dict(row, evidence=[dict(e, quote=context['cues'][e['textGroupId']]) for e in row['evidence']])
            for row in valid_design()['candidates']]}, context)
        rebound = design.rebind(early, PUBLISHED)
        self.assertNotIn('contentBasis', rebound)
        self.assertEqual(rebound['contentSha256'], 'b' * 64)
        self.assertEqual(rebound['artPrompt'], early['artPrompt'])
        self.assertEqual(rebound['draftedBeforePublication'], dict(
            candidateTextSha256=context['contentSha256'],
            changedEvidence=[dict(textGroupId='translation-asr-u0445', draftedQuote='房子会倒，但你有印记。',
                                  publishedQuote='房子会倒，但你很安全，你有标记。')]))
        result = design.validate_design(rebound, PUBLISHED)
        self.assertEqual(result['choice']['candidateId'], 'seal')
        self.assertEqual(result['candidates'][1]['evidence'][0]['quote'], '房子会倒，但你很安全，你有标记。')

    def test_rebinding_refuses_another_page_title_source_or_a_missing_sentence(self):
        early = drafted_early(self.early())
        for changed, message in ((dict(title='另一个讲题'), 'title changed'), (dict(scripture='启示录 15 章'), 'scripture changed'),
                                 (dict(sourceIdentitySha256='c' * 64), 'sourceIdentitySha256'), (dict(pageId='other'), 'pageId')):
            with self.assertRaisesRegex(design.DesignError, message):
                design.rebind(early, dict(PUBLISHED, **changed))
        fewer = dict(PUBLISHED, cues={key: text for key, text in CONTEXT['cues'].items() if key != 'translation-asr-u0189'})
        with self.assertRaisesRegex(design.DesignError, 'no longer in the published content'):
            design.rebind(early, fewer)
        with self.assertRaisesRegex(design.DesignError, 'only a design drafted before publication'):
            design.rebind(dict(valid_design(), **IDENTITY), PUBLISHED)

    def test_a_reworded_sentence_that_lost_the_anchor_term_fails_the_usual_rule(self):
        early = drafted_early(self.early())
        early['title'] = PUBLISHED_WITHOUT_TERM['title']
        early['candidates'][0]['anchorTier'] = 'passage'
        early['candidates'][0]['evidence'][0]['tier'] = 'passage'
        rebound = design.rebind(early, PUBLISHED_WITHOUT_TERM)
        with self.assertRaisesRegex(design.DesignError, 'anchor term'):
            design.validate_design(rebound, PUBLISHED_WITHOUT_TERM)

    def test_the_command_validates_a_candidate_and_rebinds_it_onto_the_release(self):
        context_path = candidate_file(self.folder)
        early_path = self.folder / 'draft.json'
        early_path.write_text(json.dumps(drafted_early(self.early()), ensure_ascii=False), encoding='utf-8')
        receipt = design.run(early_path, None, 'page', 'zh-Hans', self.folder / 'early', context_path=context_path)
        self.assertEqual(receipt['contentBasis'], design.CANDIDATE_BASIS)
        self.assertNotIn('draftedBeforePublication', receipt)
        with mock.patch.object(design, 'load_context', return_value=PUBLISHED):
            final = design.run(self.folder / 'early' / 'poster-design.json', 'release', 'page', 'zh-Hans',
                               self.folder / 'final', rebind_draft=True)
            with self.assertRaisesRegex(design.DesignError, 'drafted from other content'):
                design.run(self.folder / 'early' / 'poster-design.json', 'release', 'page', 'zh-Hans', self.folder / 'direct')
        self.assertNotIn('contentBasis', final)
        self.assertEqual(final['contentSha256'], 'b' * 64)
        self.assertEqual(final['draftedBeforePublication']['changedEvidence'], [])
        self.assertEqual((self.folder / 'final' / 'art-prompt.txt').read_bytes(), (self.folder / 'early' / 'art-prompt.txt').read_bytes())
        with self.assertRaisesRegex(design.DesignError, 'not both'):
            design.run(early_path, 'release', 'page', 'zh-Hans', self.folder / 'both', context_path=context_path)


PUBLISHED_WITHOUT_TERM = dict(PUBLISHED, title='属祂的人', cues=dict(CONTEXT['cues'], **{'translation-asr-u0163': '祂保守你。'}))


if __name__ == '__main__':
    unittest.main()
