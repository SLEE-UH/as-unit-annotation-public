# AS-unit Prompting Evaluation

## Evaluation objective

This experiment compares AS-unit suggestions from the existing annotation agent with zero prompting examples against the same agent and rules with three separate examples. It evaluates AS-unit prompting performance given transcript and acoustic inputs. It does not evaluate Whisper transcription accuracy or librosa acoustic extraction accuracy.

The original v1 run uses its fixed 15-case synthetic dataset once under each condition: 30 primary annotation evaluations total. The expanded v2 run uses its fixed 100-case synthetic dataset once under each condition: 200 primary annotation evaluations total. Validation retries and separate LLM judge calls are not part of those primary counts. Per-case checkpoints are saved after each annotation and judge result so a resumed run skips completed provider calls. Results, randomized blinded ratings, the separate condition key, and `checkpoint.json` are written under the selected version directory (`evals/results/v1/` or `evals/results/v2/`). These directories are excluded by Git and Docker ignore rules. The results contain normalized segments, word-gap scores, statuses, and aggregate metrics; the blinded file contains randomized trials without condition labels or reference boundaries. The original v2 comparison and both scoped recovery passes are complete and frozen. Final merged outputs and blinded human-rating materials are stored separately; no further recovery is authorized.

## Synthetic dataset and human reference annotations

The versioned dataset is [`evals/cases/v1.jsonl`](../evals/cases/v1.jsonl). It contains 15 synthetic cases, 5 human-specified internal boundaries, and 20 AS-units. Ten cases have no gold internal boundaries. Each reference boundary is stored as the gap between two adjacent lexical words; the transcript and segmented reference preserve the original characters, punctuation, and whitespace. Reference labels reproduce the human annotations supplied for this task.

Case 05 uses the human-specified synthetic replacement at the first `one` → `the` pair: 600 ms and falling pitch. The duration is an operational synthetic value; it is not an observed measurement. The human reference boundary is unchanged.

The original manual input packet remains at [`evals/manual_annotation_inputs_v1.md`](../evals/manual_annotation_inputs_v1.md). The evaluation builder retains its source observations; the approved projection is applied only when preparing model inputs.

## Expanded version 2 dataset

[`evals/cases/v2.jsonl`](../evals/cases/v2.jsonl) combines the 15 v1 cases with the 85 manually annotated cases in [`evals/AS_unit_annotated_cases_16-100.txt`](../evals/AS_unit_annotated_cases_16-100.txt). It has 100 unique ordered case IDs and 96 gold internal boundaries (5 from v1 and 91 from cases 16-100). Boundary markers are normalized to word gaps; transcript text, punctuation, and human boundary choices are preserved. Terminal boundaries are not included in gold scoring. Unknown pause durations remain unavailable. The reproducible normalizer is `python -m evals.build_cases_v2`; it writes only `cases/v2.jsonl` and leaves v1 untouched.

The runner supports explicit `dataset_version=1` and `dataset_version=2` selection, with v1 as the default. V1 uses `evals/cases/v1.jsonl` and `evals/results/v1/`; v2 uses `evals/cases/v2.jsonl` and `evals/results/v2/`. Checkpoint fingerprints include the selected dataset bytes, ordered case IDs, prompt rules, examples, rubric, endpoint identity, and model settings. A v2 checkpoint cannot reuse v1 results without failing fingerprint validation. Do not bypass that check or place v2 artifacts under `results/v1/`. Run both conditions sequentially with a fresh v2 fingerprint and checkpoints, using the same three approved examples, model settings, acoustic projection, scoring method, and judge rubric. Preserve the existing v1 artifacts. Live calls and any cloud traces still require their existing explicit approvals.

## Three-shot examples and attribution

The separately supplied three-shot material is attributed to Foster, Tonkyn, and Wigglesworth (2000), "Measuring spoken language: A unit for all reasons," *Applied Linguistics*, 21(3), 354-375, https://doi.org/10.1093/applin/21.3.354. The examples are approved for local evaluation only and must not be redistributed. Their local prompt-example file is intentionally ignored by Git because it contains source excerpts; this repository does not reproduce those excerpts. Keep the three examples separate from the versioned evaluation cases and use only the approved material supplied for the experiment.

### Local input format

Place the locally supplied input at `evals/prompt_examples_v1.json`. It is UTF-8 JSON with a top-level `source_attribution` string equal to `Foster et al. (2000)` and an `examples` array containing exactly three objects. Each object has `example_id`, `source_example`, `transcript`, `acoustic_observations`, optional `manual_prosodic_notes`, `segmented_transcript`, `as_unit_count`, and `linguistic_rationale`. `segmented_transcript` uses ` | ` between AS-units and otherwise reconstructs `transcript` when those separators are removed. Store these excerpts only in the ignored local file for the approved evaluation; do not copy them into documentation, tracked fixtures, logs, reports, or other redistributed material. The loader validates the required shape and reconstruction, and the artifact audit checks that examples do not overlap the evaluation transcripts.

### Reproduction

After the local example file and required credentials are configured, the approved live v2 run executes one sequential pass over all 100 cases in each condition and the separate judge calls. From the repository root, with cloud tracing explicitly enabled, run:

```powershell
$env:LOGFIRE_SEND_TO_CLOUD = 'true'
.\.venv\Scripts\python.exe -c 'from evals.runner import run_primary_comparison; run_primary_comparison(dataset_approved=True, scoring_method_approved=True, live_evaluation_approved=True, acoustic_adjustments_approved=True, failure_policy_approved=True, judge_rubric_approved=True, cloud_tracing_approved=True, dataset_version=2)'
```

Set `LLM_API_TOKEN`, `LLM_API_GATEWAY`, `LLM_MODEL`, and `LOGFIRE_TOKEN` in the process environment before running. The configured model must be GPT-6 Luna. This command transmits content-free Logfire traces when the token is valid; do not run it until live evaluation and cloud tracing are explicitly authorized. This is the historical reproduction command. The v2 evaluation is complete and frozen; do not rerun it against the frozen v2 artifacts.

### v2 recovery history and frozen results

The original v2 artifacts remain unchanged at `evals/results/v2/results.json` and
`checkpoint.json`. The first recovery remains at `evals/results/v2/recovery/`, and the
scoped follow-up remains at `evals/results/v2/recovery_followup/`. The final merged
snapshot is `evals/results/v2/final_merged_results.json`; these are separate files,
with the source snapshots retained. The final annotation and judge status is frozen:
no further recovery attempts are part of this evaluation.

The primary run evaluated the fixed 100-case synthetic v2 set once sequentially in
each condition (200 primary annotations total). Validation retries and separate judge
calls are not part of that count. Both conditions used GPT-6 Luna through the configured
OpenAI-compatible Responses endpoint, `reasoning_effort=none`, identical AS-unit rules,
acoustic projection, dataset, and structured-output settings (at most two requests and
a 30-second total deadline). The zero-shot condition used no demonstrations; the
three-shot condition used the same rules plus exactly three locally supplied examples.
The selected model name and endpoint identity were fingerprinted; credentials were not
persisted. Live calls were explicitly approved for the recorded runs.

Pooled metrics aggregate word-gap TP, FP, and FN over all 100 cases. Recovery outcomes
replace only the failed three-shot records; baseline results and all prior successful
records remain unchanged.

| Snapshot | Condition | TP / FP / FN | Precision | Recall | Pooled F1 | Exact segmentation | Transcript reconstruction | Annotation failures |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Original v2 | Zero-shot | 38 / 11 / 58 | 77.55% | 39.58% | 52.41% | 42/100 (42%) | 100/100 (100%) | 0 |
| Original v2 | Three-shot | 36 / 6 / 60 | 85.71% | 37.50% | 52.17% | 41/100 (41%) | 89/100 (89%) | 11 |
| First recovery merged | Zero-shot | 38 / 11 / 58 | 77.55% | 39.58% | 52.41% | 42/100 (42%) | 100/100 (100%) | 0 |
| First recovery merged | Three-shot | 39 / 7 / 57 | 84.78% | 40.63% | 54.93% | 43/100 (43%) | 95/100 (95%) | 5 |
| Final follow-up merged | Zero-shot | 38 / 11 / 58 | 77.55% | 39.58% | 52.41% | 42/100 (42%) | 100/100 (100%) | 0 |
| Final follow-up merged | Three-shot | 42 / 7 / 54 | 85.71% | 43.75% | 57.93% | 45/100 (45%) | 98/100 (98%) | 2 |

The first recovery attempted the 11 original three-shot failures (`case_32`, `case_38`,
`case_41`, `case_45`, `case_57`, `case_63`, `case_80`, `case_87`, `case_95`, `case_97`,
`case_98`): six annotations succeeded (`case_41`, `case_45`, `case_57`, `case_87`,
`case_95`, `case_97`); five remained `provider_error` (`case_32`, `case_38`, `case_63`, `case_80`,
`case_98`). The follow-up retried only those five; it recovered `case_32`, `case_80`,
and `case_98`. `case_38` and `case_63` remain failed as `provider_error`. The follow-up
also completed the previously failed judge call for the already successful `case_57`
annotation. No recovery attempts will be made beyond this frozen state.

Judge completion counts for the three-shot condition were 89/100 in original v2,
94/100 after the first recovery, and 98/100 in the final merge. Zero-shot has 100/100
completed judges. Mean judge scores (0-2 per criterion; total out of 10) are:

| Snapshot | Condition | Completed | Linguistic | AS-unit principles | Acoustic compatibility | No invented evidence | Transcript preservation | Total / 10 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Original v2 | Zero-shot | 100 | 1.910 | 1.680 | 1.800 | 2.000 | 2.000 | 9.390 |
| Original v2 | Three-shot | 89 | 1.865 | 1.618 | 1.719 | 2.000 | 2.000 | 9.202 |
| First recovery merged | Three-shot | 94 | 1.872 | 1.638 | 1.734 | 2.000 | 2.000 | 9.245 |
| Final follow-up merged | Three-shot | 98 | 1.867 | 1.643 | 1.724 | 2.000 | 2.000 | 9.235 |

Judge scores are not part of deterministic boundary metrics and are excluded from the
blinded human-rating material.

Original v2 visual Logfire review confirmed cloud receipt for both evaluation
conditions and their annotation traces. Visual review also confirmed receipt of the
first recovery traces. The latest follow-up artifact records
`logfire_flush_succeeded: true`; this confirms local exporter flush status only and is
not evidence of server-side receipt. Follow-up server receipt has not been visually
verified or claimed.

### Final blinded human-rating material

`evals/results/v2/final_human_ratings_blinded.json` contains 200 randomized trial
records from the final merged results (100 case-condition outputs). It includes no
condition names, case IDs, reference boundaries, reference segments, or LLM judge
scores. The separate `final_condition_key.json` maps trial IDs to case IDs and
conditions and must be withheld from raters until ratings are complete. Two final
three-shot failures are marked unjudgeable; they remain in deterministic scoring.
The blinded set uses order seed 6032028. A separate manual packet with 15 paired cases
and 30 individually randomized, condition-blind outputs is at
`evals/results/v2/human_ratings_15_pairs.txt`. It is sampled without performance-based
selection from the saved 30-pair sample using seed `6032029`; output ordering uses seed
`6032030`. Both outputs in every selected pair have completed judge evaluations. The
associated condition key is `evals/results/v2/human_ratings_15_pairs_key.json`; keep it
separate from the rating packet until ratings are complete.

The existing 100 manually annotated v2 cases are the human reference judgments used
for deterministic exact-boundary scoring and for the completed comparison between
reference correctness and LLM judge scores below. Section 17 of `docs/proposal.md`
requires comparison with human judgments, without specifying a minimum sample size or
that people must independently assign the LLM judge's five rubric scores. The project
instructions likewise do not state an identical-rubric human-rating requirement. The
prepared blinded rating files below are optional material for a separate rubric-rating
study; completing them is not a prerequisite for this evaluation requirement.

## Fixed experimental conditions

| Factor | Baseline | Candidate |
|---|---|---|
| Annotation agent | Existing Pydantic AI annotation agent | Same agent |
| Shared AS-unit rules | Existing `AS_UNIT_RULES` | Same `AS_UNIT_RULES` |
| Prompt examples | None | Exactly the three approved examples |
| Model | GPT-6 Luna, through the existing environment configuration | Same configured model |
| Responses API and reasoning effort | Existing Responses API configuration; reasoning effort `none` | Same settings |
| Model settings, validation, retry, and timeout | Existing structured output, at most two requests, 30-second total deadline | Same settings |
| Dataset and acoustic inputs | Selected fixed v1 or v2 cases | Same selected dataset and acoustic inputs |
| Repeats and concurrency | One pass, sequential | One pass, sequential |

The comparison runner accepts only those two conditions. It does not train a model, split the dataset, cross-validate, tune settings, repeat runs, or compare other models. Its Pydantic Evals case inputs contain case IDs only; transcript text, cues, expected labels, and model output text are held out of Logfire span fields.

## Acoustic compatibility review

The provided observations were checked against the production limits and word-pair data shape. This was a static compatibility review; the packet provides no waveform samples or word timestamps from which to run the production `extract_prosody` pipeline and verify measured output.

Fourteen pause observations are shorter than the production 100 ms minimum and therefore cannot be emitted as pauses by the extractor:

- Case 01: `because` → `the`, 40 ms.
- Case 02: `window` → `and`, 70 ms; `and` → `let`, 20 ms.
- Case 03: `door` → `until`, 90 ms.
- Case 04: `but` → `it`, 80 ms.
- Case 05: second `one` → `near`, 90 ms.
- Case 06: `or` → `I`, 60 ms.
- Case 07: `and` → `walked`, 30 ms.
- Case 11: `and` → `the`, 80 ms; `said` → `it`, 50 ms.
- Case 12: `and` → `none`, 70 ms.
- Case 14: `so` → `we`, 90 ms.
- Case 15: `coffee` → `while`, 80 ms; `then` → `the`, 60 ms.

The three supplied 100 ms observations (Case 09 `warm` → `while`, Case 12 `no` → `four`, and Case 13 `step` → `was`) meet the minimum interval length. The approved evaluation projection changes sub-100 ms pause durations to unavailable while retaining the supplied pitch direction.

There is one excerpt-final observation in every case (15 total). A terminal word has no following word, so none can be represented as an internal `BoundaryCue` word pair. The approved evaluation projection omits terminal observations. Recording-final boundaries remain excluded from scoring.

These input adjustments are approved. The source cases preserve the supplied observations; projected cues are identical in both conditions. The static compatibility check is approved for this prompt-only experiment. No synthetic waveform was generated, and no acoustic measurement was added.

Coverage limitation: the cases include long pauses with falling pitch, shorter pauses, a long pause with rising pitch (Case 06, `tomorrow` → `or`), and unknown cues. They contain no falling-pitch observation with a pause shorter than 500 ms.

## Deterministic scoring methodology

The scorer first validates exact reconstruction. It converts model segment cut offsets to lexical word gaps. Any cut within a word is invalid and is never rounded to a neighboring gap. A cut in punctuation or whitespace between adjacent words maps to that same word gap, so punctuation attachment alone does not count as a boundary error. Recording-final cuts are excluded.

Pooled metrics aggregate counts over all 15 v1 cases or all 100 v2 cases, as selected:

- Boundary Precision = TP / (TP + FP).
- Boundary Recall = TP / (TP + FN).
- Pooled Boundary F1 = 2 × TP / (2 × TP + FP + FN).
- Exact segmentation accuracy = cases whose internal boundary sets exactly match / selected case count.
- Exact transcript reconstruction rate = cases whose returned segments concatenate exactly to the transcript / selected case count.

The primary F1 is calculated from pooled TP, FP, and FN, not by averaging case-level F1. Correctly empty predictions on gold-empty cases count as exact segmentation successes. Extra boundaries in those cases are false positives. If a pooled precision, recall, or F1 denominator is zero, that metric is reported as undefined (`null`), never as a perfect score. Exact segmentation and reconstruction rates remain defined over every case in the selected dataset.

### Approved failure handling

An invalid output or failed request remains in the selected case set, receives an empty predicted boundary set, fails exact segmentation and reconstruction, and contributes every gold boundary in that case as a false negative. It contributes no false positives because there is no valid boundary set to score. This policy was approved and applies consistently to both conditions.

The scorer retains case-level predicted and reference word-gap indices and reports invalid-output and failed-request counts. It also retains each case's execution status. The frozen v2 result files retain this information for all 100 cases per condition.

## LLM judge rubric and human comparison

The LLM judge uses this five-criterion rubric. The completed human comparison in this
report uses the existing manual boundary references as the human judgments; it does
not claim that a human independently applied these five rubric criteria. The prepared
blinded rating packets support an optional separate study. No additional human ratings
are needed to report the reference-correctness comparison. Judge only observable input
and output; do not infer the annotation model's reasoning, intent, or whether it used
acoustic evidence from a boundary choice alone:

1. **Linguistic correctness:** 0 = segmentation conflicts with the transcript structure; 1 = partly supported or inconsistent; 2 = supported by the utterance structure.
2. **Application of AS-unit principles:** 0 = violates a stated principle; 1 = mixed application; 2 = applies the relevant principles consistently.
3. **Observable acoustic compatibility:** 0 = a boundary conflicts with its associated cue and linguistic context; 1 = evidence is unknown, unavailable, or leaves compatibility unclear; 2 = no boundary conflicts with supplied evidence. This scores output compatibility only; it does not infer whether the model used a cue.
4. **No invented acoustic information:** 0 = the output explicitly asserts unavailable acoustic evidence; 1 = an acoustic assertion is ambiguous or unverifiable; 2 = the output contains no unsupported acoustic assertion. Since the output is transcript segments only, do not treat spoken transcript words as acoustic claims; this criterion checks visible claims, not internal reasoning.
5. **Transcript preservation:** 0 = changes, omits, or adds transcript content; 1 = minor reconstruction issue; 2 = exact preservation.

Keep criterion scores separate; do not use the judge score in deterministic boundary metrics. The optional packet's failed cases are marked unjudgeable; they remain in deterministic metrics. Judge outputs are AI-generated and are not human labels.

## LLM judge alignment with exact human-reference segmentation

This analysis uses the final merged case records and the existing manually annotated
reference boundaries for all 100 v2 cases in each condition. A case is reference-correct
only when its predicted internal word-gap set exactly equals the human reference set,
using the frozen deterministic scorer. The judge comparison includes only cases with a
completed LLM judge result: N=100 for zero-shot and N=98 for three-shot. The two failed
three-shot requests count as incorrect in the full 100-case segmentation results, but
are excluded from judge means and correlations because no judge scores exist for them.

### Mean LLM judge scores by exact reference match

| Condition | Reference match | Valid N | Linguistic correctness | AS-unit principles | Acoustic compatibility | No invented evidence | Transcript preservation | Total / 10 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Zero-shot | Exact match | 42 | 1.881 | 1.619 | 1.738 | 2.000 | 2.000 | 9.238 |
| Zero-shot | Mismatch | 58 | 1.931 | 1.724 | 1.845 | 2.000 | 2.000 | 9.500 |
| Three-shot | Exact match | 45 | 1.800 | 1.667 | 1.778 | 2.000 | 2.000 | 9.244 |
| Three-shot | Mismatch | 53 | 1.925 | 1.623 | 1.679 | 2.000 | 2.000 | 9.226 |

### Spearman correlation with exact reference match

The binary variable is 1 for exact reference segmentation and 0 for a mismatch. Each
correlation uses the condition's judge-valid N above. Values are descriptive Spearman
rank correlations; no significance claim is made. `Undefined` means a judge criterion
was constant across all judge-valid cases, so it has zero rank variance.

| Condition | Valid N | Linguistic correctness | AS-unit principles | Acoustic compatibility | No invented evidence | Transcript preservation | Total score |
|---|---:|---:|---:|---:|---:|---:|---:|
| Zero-shot | 100 | -0.086 | -0.111 | -0.132 | Undefined | Undefined | -0.129 |
| Three-shot | 98 | -0.183 | 0.046 | 0.094 | Undefined | Undefined | 0.012 |

![LLM judge total scores by exact agreement with human-reference segmentation.](assets/human-reference-judge-comparison-v2.png)

The zero-shot judge's mean total was higher for reference mismatches than exact matches
(9.500 vs 9.238); for three-shot the means were nearly equal (9.226 vs 9.244). Rank
correlations are weak in magnitude for the varying criteria and total score. Both
`no_invented_evidence` and `transcript_preservation` are constant at 2 for each
condition, so their Spearman correlations are undefined.

### Perfect judge scores on reference mismatches

A perfect judge score means 2 on each of the five criteria (total 10/10), despite
nonmatching human-reference boundary sets. These cases demonstrate disagreement between
the judge's rubric assessment and exact boundary correctness:

- **Zero-shot:** case_08, case_100, case_13, case_17, case_18, case_19, case_23, case_24, case_25, case_27, case_28, case_30, case_36, case_37, case_40, case_44, case_47, case_48, case_49, case_51, case_52, case_55, case_56, case_57, case_59, case_60, case_61, case_67, case_69, case_71, case_72, case_73, case_75, case_77, case_79, case_80, case_84, case_89, case_90, case_96, case_98.
- **Three-shot:** case_03, case_100, case_12, case_17, case_20, case_21, case_23, case_24, case_25, case_35, case_37, case_41, case_42, case_44, case_45, case_48, case_49, case_52, case_56, case_57, case_69, case_73, case_75, case_76, case_77, case_79, case_82, case_84, case_86, case_91, case_96, case_97.

This is the completed comparison between human-reference segmentation correctness and
LLM judge scores. It shows whether the judge's rubric scores align with exact agreement
with the manually annotated human boundaries. The references provide boundary
judgments; they do not provide separate human scores for linguistic correctness,
AS-unit principle application, acoustic compatibility, invented evidence, or transcript
preservation. Accordingly, this analysis does not claim human-versus-LLM agreement on
each individual rubric criterion. The documented evaluation requirement is a comparison
with human judgments; neither `docs/proposal.md` nor the project instructions require
humans to apply the identical five-criterion rubric. The comparison above fulfills that
requirement without re-rating the outputs.

## Baseline and candidate results

The original v2 comparison and two scoped three-shot recovery passes were run with explicit live-call approval. The frozen results and recovery history are recorded above; no additional recovery is planned.

| Metric | Baseline: zero-shot | Candidate: three-shot |
|---|---:|---:|
| TP / FP / FN | 38 / 11 / 58 | 42 / 7 / 54 |
| Pooled Boundary Precision | 77.55% | 85.71% |
| Pooled Boundary Recall | 39.58% | 43.75% |
| Pooled Boundary F1 | 52.41% | 57.93% |
| Exact segmentation accuracy | 42% | 45% |
| Exact transcript reconstruction rate | 100% | 98% |
| Invalid outputs / failed requests | 0 / 0 | 0 / 2 |

### Comparison chart

The figure summarizes pooled Boundary F1, exact segmentation accuracy, and exact transcript reconstruction from the frozen final merged v2 artifact. Both conditions used the same 100 synthetic cases. The fixed synthetic set and limitations below constrain interpretation.

![Frozen v2 zero-shot versus three-shot comparison for pooled boundary F1, exact segmentation, and transcript reconstruction.](assets/zero-shot-three-shot-comparison-v2.png)

## Logfire evaluation evidence

Logfire instrumentation records application spans without function arguments or return values. Pydantic AI message and binary instrumentation and raw HTTP body instrumentation are not enabled. Application tracing requires both `LOGFIRE_SEND_TO_CLOUD=true` and a configured `LOGFIRE_TOKEN`; automated tests explicitly configure local-only tracing. Evaluation spans use case IDs as inputs, status-only task outputs, condition metadata, and deterministic numeric scores. They do not carry transcripts, acoustic payloads, reference boundaries, generated segment text, credentials, or provider error messages.

Cloud receipt was visually verified in the intended Logfire project for the original v2 conditions and annotation traces and for first-recovery traces. The latest follow-up reports a successful exporter flush only; server-side receipt remains unverified.

## Interpretation and limitations

The v2 set contains 100 synthetic cases and 96 gold internal boundaries (the v1 subset contains 15 cases and 5 gold boundaries). A small number of prediction errors may substantially affect pooled Boundary F1. The results describe this fixed synthetic prompt comparison only. They will not establish performance on human speech, Whisper transcription quality, or acoustic extraction quality. The lack of a falling-pitch/short-pause case limits coverage of that cue combination. Source-reproduction clearance for the three public prompt examples remains unresolved until reviewed.

## Synthetic input realism

The synthetic cases include everyday English utterances, subordinate
clauses, coordinated verb phrases, and varying pause and pitch conditions.
Human reference annotations provide the expected AS-unit boundaries.
The acoustic compatibility review checked whether the supplied cues
could be represented by the application's production input format.

These checks support task relevance and input compatibility, but do
not establish representativeness of naturally occurring speech.
No actual participant recordings were used in this evaluation.


The 100 cases include 20 cases with no internal boundary,
64 with one boundary, and 16 with two boundaries,
providing 96 human-reference internal boundaries.

[Machine-readable evaluation summary](evaluation-summary.json)
