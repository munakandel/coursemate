import pytest

import study_tasks


@pytest.mark.parametrize("text", [
    "generate flashcards", "Make me some flash cards from these files", "quiz me",
    "Create study cards for both lectures", "turn this into flashcards",
])
def test_broad_study_set_requests(text):
    assert study_tasks.is_broad_flashcard_request(text)


@pytest.mark.parametrize("text", [
    "What is A* search?", "Are flashcards a good way to study?", "", None,
])
def test_ordinary_questions(text):
    assert not study_tasks.is_broad_flashcard_request(text)
