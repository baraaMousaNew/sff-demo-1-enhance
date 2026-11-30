from abc import ABC, abstractmethod

from utils.asserter.report_row_type import ReportRowType


class AbstractAsserterContext(ABC):
    """What the test runner (utils/allure_wrapper.py) calls on a response, whatever its protocol.

    Implementations: XMLAsserterContext (SOAP) and JsonAsserterContext (REST). A request mapper picks the right one
    through AbstractRequestMapper.create_asserter().
    """

    @abstractmethod
    def assert_error_exists(self, test_case, assert_text, request_template, assert_object_element: bool = False,
                            assert_field_additional: bool = False, expected_type: ReportRowType = ReportRowType.ERROR,
                            template_flow=None):
        ...

    @abstractmethod
    def assert_error_doesnt_exist(self, test_case, request_template, assert_text: bool = False,
                                  assert_object_element: bool = False, assert_field_additional: bool = False,
                                  expected_type: ReportRowType = None, template_flow=None):
        ...

    @abstractmethod
    def custom_assert(self, test_case, request_template, template_flow=None):
        ...
