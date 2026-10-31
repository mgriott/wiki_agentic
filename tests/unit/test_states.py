from __future__ import annotations

import itertools

import pytest

from wiki_agentica.domain.errors import InvalidStateTransitionError
from wiki_agentica.domain.states import (
    JOB_TRANSITIONS,
    TERMINAL_JOB_STATES,
    JobState,
    PublicationStatus,
    can_transition,
    ensure_publication_transition,
    ensure_transition,
)

HAPPY_PATH = [
    JobState.RECEIVED,
    JobState.EXTRACTED,
    JobState.NORMALIZED,
    JobState.VALIDATED,
    JobState.CHUNKED,
    JobState.INDEXED,
    JobState.PUBLISHED,
]


def test_every_state_has_a_transition_entry() -> None:
    assert set(JOB_TRANSITIONS) == set(JobState)


def test_happy_path_is_valid() -> None:
    for source, target in itertools.pairwise(HAPPY_PATH):
        ensure_transition(source, target)


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (JobState.RECEIVED, JobState.DUPLICATE),
        (JobState.RECEIVED, JobState.REJECTED),
        (JobState.RECEIVED, JobState.FAILED),
        (JobState.NORMALIZED, JobState.NEEDS_REVIEW),
        (JobState.NORMALIZED, JobState.QUARANTINED),
        (JobState.NEEDS_REVIEW, JobState.VALIDATED),
        (JobState.NEEDS_REVIEW, JobState.QUARANTINED),
        (JobState.VALIDATED, JobState.QUARANTINED),
        (JobState.VALIDATED, JobState.FAILED),
        (JobState.INDEXED, JobState.FAILED),
        (JobState.FAILED, JobState.RECEIVED),
    ],
)
def test_branch_transitions_are_valid(source: JobState, target: JobState) -> None:
    assert can_transition(source, target)


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (JobState.RECEIVED, JobState.PUBLISHED),
        (JobState.NORMALIZED, JobState.CHUNKED),  # no se salta la validación
        (JobState.NEEDS_REVIEW, JobState.PUBLISHED),  # la revisión no publica directo
        (JobState.PUBLISHED, JobState.RECEIVED),
        (JobState.QUARANTINED, JobState.VALIDATED),
        (JobState.DUPLICATE, JobState.RECEIVED),
    ],
)
def test_invalid_transitions_raise(source: JobState, target: JobState) -> None:
    with pytest.raises(InvalidStateTransitionError) as info:
        ensure_transition(source, target)
    assert info.value.source == source.value
    assert info.value.target == target.value


def test_terminals_have_no_exit_except_failed_retry() -> None:
    for state in TERMINAL_JOB_STATES:
        expected = {JobState.RECEIVED} if state is JobState.FAILED else set()
        assert JOB_TRANSITIONS[state] == expected
        assert state.is_terminal


def test_needs_review_is_a_pause_not_terminal() -> None:
    assert JobState.NEEDS_REVIEW.is_paused
    assert not JobState.NEEDS_REVIEW.is_terminal


def test_every_non_terminal_state_reaches_a_terminal() -> None:
    for start in JobState:
        seen, frontier = {start}, [start]
        while frontier:
            for nxt in JOB_TRANSITIONS[frontier.pop()]:
                if nxt not in seen:
                    seen.add(nxt)
                    frontier.append(nxt)
        assert seen & TERMINAL_JOB_STATES, start


def test_publication_transitions() -> None:
    ensure_publication_transition(PublicationStatus.PENDING_REVIEW, PublicationStatus.PUBLISHED)
    ensure_publication_transition(PublicationStatus.APPROVED, PublicationStatus.PUBLISHED)
    with pytest.raises(InvalidStateTransitionError):
        ensure_publication_transition(PublicationStatus.QUARANTINED, PublicationStatus.PUBLISHED)
