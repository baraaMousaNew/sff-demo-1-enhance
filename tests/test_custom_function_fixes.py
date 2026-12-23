"""Regression tests for custom function bugs found while writing the Help tab's function catalog."""
import re

from functions import custom_functions as cf
from utils.asserter.error_text_processor import ErrorTextProcessor


def test_a_function_that_gives_a_number_works_in_check_columns():
    text = ErrorTextProcessor("Amount {{CUSTOM.generate_random_number(3)}}", None).process_error_text()
    assert re.fullmatch(r"Amount \d{3}", text)


def test_person_data_reads_the_first_sheet():
    for kind in ("nationality", "location", "emirate"):
        value = str(cf.generate_person_data(kind))
        assert value and "not found" not in value and not value.startswith("Error"), (kind, value)


def test_generate_filename():
    assert re.fullmatch(r"test_file_\w{6}_\d{8}_\d{6}\.zip", cf.generate_filename("zip"))
    assert re.fullmatch(r"test_file_\w{6}\.xml", cf.generate_filename("xml", "false"))


def test_remove_last_chars_from_string():
    assert cf.remove_last_chars_from_string("abcdef", "2") == "abcd"
    assert cf.remove_last_chars_from_string("abcdef", "0") == "abcdef"


def test_expired_icd_code_flag_ignores_case():
    assert not str(cf.get_random_icd_code("TRUE")).startswith(("No ", "Column", "Error"))
