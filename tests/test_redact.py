"""Redaction: personal data and secrets go, ordinary question text stays untouched."""

import pytest

from taxi_sql_agent.redact import redact, redact_obj


def test_email_is_removed_and_counted():
    text, counts = redact("I am jane.doe+taxi@example.co.uk, how many trips were there?")
    assert "jane" not in text and "[REDACTED_EMAIL]" in text
    assert counts == {"email": 1}


@pytest.mark.parametrize(
    "phone", ["+1 212 555 0100", "(212) 555-0100", "212-555-0100", "212.555.0100", "+91 98765 43210"]
)
def test_phone_numbers_in_common_forms(phone):
    text, counts = redact(f"call me on {phone} about the trips")
    assert counts == {"phone": 1}, text
    assert phone not in text


def test_api_key_pattern_and_exact_secret_value():
    text, counts = redact(
        "key sk-ant-api03-AbCdEf123456_xyz and also hunter2secret", secrets=("hunter2secret",)
    )
    assert "sk-ant" not in text and "hunter2secret" not in text
    assert counts == {"secret": 1, "api_key": 1}


@pytest.mark.parametrize(
    "safe",
    [
        "How many trips started between 2024-01-01 00:00:00 and 2024-01-15?",
        "There were 2,964,624 trips and 140162 rows with nulls.",
        "Zones 103, 104 and 105 share the name Governor's Island/Ellis Island/Liberty Island.",
        "Average fare 18.17 for trips over 10.5 miles",
        "LocationID 264 is Unknown",
    ],
)
def test_ordinary_question_text_is_untouched(safe):
    assert redact(safe) == (safe, {})


def test_redact_obj_walks_nested_values():
    obj = {"input": "mail a@b.io", "rows": [["x@y.com", 3]], "n": 5}
    assert redact_obj(obj) == {
        "input": "mail [REDACTED_EMAIL]",
        "rows": [["[REDACTED_EMAIL]", 3]],
        "n": 5,
    }
