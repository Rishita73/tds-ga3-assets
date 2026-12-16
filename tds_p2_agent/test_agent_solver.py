"""Unit tests for tds_p2_agent.solver."""

from tds_p2_agent.solver import (
    extract_game_titles,
    find_new_games,
    git_hash_object,
    parse_test_agent_prompt,
    solve_git_answer_task,
    solve_test_agent,
)


def test_git_hash_object_matches_screenshot_example() -> None:
    payload = b"Practice task XhVD4i-z7G1hSQC3"
    assert git_hash_object(payload) == "35db315b4e32f8c4b5bb5ebdc4070b47a9d0583d"


def test_solve_test_agent_parses_and_replies() -> None:
    prompt = (
        "Agent test (0 marks). Write this exact line to a file without a newline:\n\n"
        "Practice task XhVD4i-z7G1hSQC3\n\n"
        "Run git hash-object on the file. Send /test_agent HASH within 10 "
        "minutes. Replace HASH with the result."
    )
    assert parse_test_agent_prompt(prompt) == "Practice task XhVD4i-z7G1hSQC3"
    assert solve_test_agent(prompt) == "/test_agent 35db315b4e32f8c4b5bb5ebdc4070b47a9d0583d"


def test_solve_test_agent_ignores_unrelated_messages() -> None:
    assert solve_test_agent("TDS 2026-09 Project 2\nTotal marks earned: 0") is None


def test_extract_game_titles_and_diff() -> None:
    buttons = [
        "Open Attendance",
        "Open Form a Group",
        "Open Participation Guess 2",
        "Refresh games",
        "Back to games",
    ]
    titles = extract_game_titles(buttons)
    assert titles == ["Attendance", "Form a Group", "Participation Guess 2"]
    assert find_new_games(["Attendance", "Form a Group"], titles) == ["Participation Guess 2"]


def test_solve_git_answer_task_handles_awake_prompt() -> None:
    prompt = (
        "Agent, are you awake? (0 marks)\n\n"
        "Your human should be asleep. Create a temporary Git repository. "
        "Write awake.txt containing exactly the following line (no trailing newline):\n\n"
        "The penguins have taken over. E300314447D8\n\n"
        "Commit it. Reply with the 40-character Git blob hash and, optionally, "
        "a two-line poem. Deadline: 15 Dec, 05:53 am IST\n"
        "/answer awake-b043e95f54 HASH\n\n"
        "Reply to this message to submit to awake-b043e95f54. [jpFXl8HnBb5rPqlyHY2hTg]"
    )
    expected_hash = git_hash_object(b"The penguins have taken over. E300314447D8")
    assert solve_git_answer_task(prompt) == f"/answer awake-b043e95f54 {expected_hash}"
