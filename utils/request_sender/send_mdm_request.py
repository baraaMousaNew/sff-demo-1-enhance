"""Senders of the MDM REST transactions (service settings in resources/rest/mdm.json)."""
from utils.rest.send_rest_request import SendRestRequest


class SendMdmRequest(SendRestRequest):
    service = "mdm"
    method = "POST"
    response_profile = "mdm_credentials"


class SendMdmBulkUsersInsert(SendMdmRequest):
    name = "MDM Bulk Users Insert"
    path = "/users"
    response_profile = "mdm_bulk"


class SendMdmUserAdd(SendMdmRequest):
    name = "MDM User Add"
    path = "/users/credentials/useradd"


class SendMdmLicenseAdd(SendMdmRequest):
    name = "MDM License Add"
    path = "/users/credentials/senders/licenseadd"


class SendMdmLicenseRemove(SendMdmRequest):
    name = "MDM License Remove"
    path = "/users/credentials/senders/licenseremove"


class SendMdmLicenseRevoke(SendMdmRequest):
    name = "MDM License Revoke"
    path = "/users/credentials/senders/licenserevoke"


class SendMdmReset(SendMdmRequest):
    name = "MDM Reset"
    path = "/users/credentials/reset"


class SendMdmUserRemove(SendMdmRequest):
    name = "MDM User Remove"
    path = "/users/credentials/revoke/userremove"


class SendMdmUserRevoke(SendMdmRequest):
    name = "MDM User Revoke"
    path = "/users/credentials/revoke/userrevoke"
