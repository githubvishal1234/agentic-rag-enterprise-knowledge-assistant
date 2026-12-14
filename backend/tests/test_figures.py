"""Flagging amounts in an answer that nothing looked up supports."""

import pytest

from app.rag.figures import amounts, unchecked_figures


@pytest.mark.parametrize("text, value", [
    ("1,02,26,070", 10226070), ("10,226,070", 10226070), ("10 226 070", 10226070),
    ("120\u202f000", 120000), ("1\u00a0004\u2009220", 1004220),
    ("Rs 44,800", 44800), ("₹1,004,220.50", 1004220.5), ("1.02 crore", 10200000),
    ("12.5 lakh", 1250000), ("3.4 million", 3400000), ("-250", -250), ("12.5%", 12.5),
])
def test_reading_amounts(text, value):
    [amount] = amounts(text)
    assert amount["value"] == pytest.approx(value)


def test_dates_ids_and_separate_numbers():
    assert amounts("On 2025-04-30 and 30/04/2025 employee SF-SAL-02 joined") == []
    assert [a["value"] for a in amounts("in 2025 2026")] == [2025, 2026]


def test_supported_amounts_pass():
    looked_up = [
        "From payroll | total_gross\n1004220.0",
        "Month: July 2025 | Basic: 64,000 | Gross Pay: 96,000",
        "calculate: 886892+2134400 = 3021292",
        "current_ratio=1.8333",
    ]
    answer = ("Total gross pay was Rs 10,04,220 (about 10.04 lakh). Basic is 64,000 and gross 96,000; "
              "together 30,21,292. The current ratio is 1.83, and 3 departments were over budget in 2025.")
    assert unchecked_figures(answer, looked_up) == []


def test_unsupported_amounts_are_flagged():
    looked_up = ["Bonus: 12,800 | Net Pay: 90,040"]
    answer = "The bonus is Rs 12,800 and net pay Rs 90,400, so tax was about 7,680.50."
    assert unchecked_figures(answer, looked_up) == ["90,400", "7,680.50"]


def test_rounding_and_percentages():
    looked_up = ["margin 0.12345", "total 1234.567"]
    assert unchecked_figures("Margin 12.3%; total 1,234.57 or about 1,235.", looked_up) == []
    assert unchecked_figures("Margin 15%.", looked_up) == ["15%"]


def test_liabilities_shown_as_positive():
    assert unchecked_figures("Salaries payable: 40,000.50", ["Salaries Payable -40000.5"]) == []
