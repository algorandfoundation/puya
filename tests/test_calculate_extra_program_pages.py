from puya.algo_constants import MAX_APP_PAGE_SIZE
from puya.utils import calculate_extra_program_pages


def test_calculate_extra_program_pages() -> None:
    assert calculate_extra_program_pages(0, 0) == 0
    assert calculate_extra_program_pages(1, 0) == 0
    assert calculate_extra_program_pages(MAX_APP_PAGE_SIZE, 0) == 0
    assert calculate_extra_program_pages(MAX_APP_PAGE_SIZE, 1) == 1
