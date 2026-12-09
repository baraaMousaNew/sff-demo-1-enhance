"""Senders of the COC Reconciliation REST services that Accela calls through Kong (settings in resources/rest/coc.json,
contract: COC Reconciliation Accela API Contract). Every service is a POST that answers with ResultCode + COCResults."""
from utils.rest.send_rest_request import SendRestRequest


class SendCocRequest(SendRestRequest):
    service = "coc"
    method = "POST"
    response_profile = "coc_results"


class SendCocDetailsEnquiry(SendCocRequest):
    name = "COC Details Enquiry"
    path = "/accela/coc/details-enquiry"


class SendCocReconciliationStatus(SendCocRequest):
    name = "COC Reconciliation Status"
    path = "/accela/coc/reconciliation-status"


class SendCocActions(SendCocRequest):
    name = "COC Actions"
    path = "/accela/coc/actions"


class SendCocPenaltyAdjustment(SendCocRequest):
    name = "COC Penalty Adjustment"
    path = "/accela/coc/penalty-adjustment"
