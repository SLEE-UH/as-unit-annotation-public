"""Block real model requests throughout the automated test suite."""

import pytest
from pydantic_ai.models import override_allow_model_requests

from app.telemetry import configure_safe_telemetry

configure_safe_telemetry(send_to_cloud=False)


@pytest.fixture(autouse=True)
def no_real_model_requests():
    with override_allow_model_requests(False):
        yield


@pytest.fixture
def synthetic_prompt_examples():
    from evals.data import PromptExample

    examples = []
    for index in range(1, 4):
        transcript = f"Synthetic evaluation fixture number {index}."
        examples.append(
            PromptExample(
                example_id=f"synthetic_fixture_{index}",
                source_example="synthetic test fixture",
                transcript=transcript,
                acoustic_observations=[],
                segmented_transcript=transcript,
                as_unit_count=1,
                linguistic_rationale="Synthetic fixture for evaluation plumbing tests.",
            )
        )
    return examples
