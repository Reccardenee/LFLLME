"""
Tests for Context Compiler + Budget LFLLME.txt:688, 725
"""

from app.core.compiler.service import ContextCompiler, BudgetAllocation, estimate_tokens, truncate_to_tokens


def test_estimate_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("a" * 400) == 100  # 4 chars per token
    assert estimate_tokens("hello world") > 0
    # Empty string edge
    assert estimate_tokens(None or "") == 0  # type: ignore


def test_truncate_to_tokens():
    text = "a" * 1000
    truncated = truncate_to_tokens(text, 100)  # 400 chars max
    assert len(truncated) < len(text)
    assert truncated.endswith("…[truncated]")
    # Short text unchanged
    short = "hello"
    assert truncate_to_tokens(short, 100) == short


def test_budget_total():
    b = BudgetAllocation(canon=1000, character_state=2000, plot=1000, previous_scene=4000, retrieved_passages=4000, style=2000, examples=4000, instructions=2000)
    # Phase 4: unified 24k budget (was 20k) — task 2k + constraints 2k now inside allocation
    # Old explicit args total 20000 for 8 fields + 4000 defaults (task+constraints) = 24000
    assert b.total == 24000
    # Also test default allocation is 24k
    default = BudgetAllocation()
    assert default.total == 24000


def test_compiler_assembles_sections_in_order():
    compiler = ContextCompiler()
    result = compiler.compile(
        system_instructions="You are a helpful writer.",
        canon="Marco is 34. Veyra is a city.",
        character_state="Marco distrusts Maria.",
        plot_state="Open thread: Who killed Elena?",
        previous_scene="Previous: Marco found a letter.",
        retrieved_passages=["Passage 1: discovery", "Passage 2: argument"],
        style_profile="POV: close third, past tense",
        style_examples="Example: 'He walked slowly.'",
        current_task="Write the next scene where Marco confronts Maria.",
    )
    prompt = result["prompt"]
    # Check order: Instructions before Canon before Character etc.
    assert prompt.index("# Instructions") < prompt.index("# Canon")
    assert prompt.index("# Canon") < prompt.index("# Character State")
    assert prompt.index("# Character State") < prompt.index("# Plot State")
    assert prompt.index("# Plot State") < prompt.index("# Previous Scene")
    assert prompt.index("# Previous Scene") < prompt.index("# Retrieved Context")
    assert "# Current Task" in prompt
    assert "Marco confronts Maria" in prompt


def test_compiler_respects_budget_truncation():
    # Use tiny budget to force truncation
    tiny = BudgetAllocation(canon=10, character_state=10, plot=10, previous_scene=10, retrieved_passages=10, style=10, examples=10, instructions=10)
    compiler = ContextCompiler(budget=tiny)

    long = "word " * 500  # ~1000 chars
    result = compiler.compile(canon=long, character_state=long, current_task="short task")

    # Each section should be truncated to ~40 chars (10 tokens *4)
    assert "…[truncated]" in result["sections"]["canon"]
    assert "…[truncated]" in result["sections"]["character_state"]
    # But current_task always included
    assert "short task" in result["prompt"]
    # Total should be near budget (plus task)
    assert result["usage"]["total"] > 0
    assert result["usage"]["total"] < 500  # much less than untruncated


def test_compiler_handles_empty_sections():
    compiler = ContextCompiler()
    result = compiler.compile(current_task="Just write something")
    # Empty sections should not appear
    assert "# Canon" not in result["prompt"]
    assert "# Character State" not in result["prompt"]
    assert "# Current Task" in result["prompt"]
    assert "Just write something" in result["prompt"]


def test_compiler_usage_breakdown():
    compiler = ContextCompiler()
    result = compiler.compile(
        system_instructions="inst",
        canon="canon text here",
        current_task="task",
        constraints="no reveal before ch30",
    )
    usage = result["usage"]
    assert "canon" in usage
    assert "instructions" in usage
    assert "current_task" in usage
    assert "constraints" in usage
    assert "total" in usage
    assert usage["total"] > 0
    # Sum of parts roughly equals total (within overhead of headers)
    assert usage["total"] >= usage["canon"]


def test_compiler_retrieved_passages_joined():
    compiler = ContextCompiler()
    result = compiler.compile(
        retrieved_passages=["First passage", "Second passage", "Third passage"],
        current_task="task",
    )
    assert "First passage" in result["prompt"]
    assert "Second passage" in result["prompt"]
    # Should be joined with blank lines
    assert result["sections"]["retrieved"].count("passage") == 3
