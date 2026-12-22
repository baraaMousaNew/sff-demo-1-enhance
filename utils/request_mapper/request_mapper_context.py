"""Which request mapper runs a test case's request name.

Adding a transaction: one line in REQUEST_MAPPERS (or ASSERTION_MAPPERS for an Assertion-tab request). Names are
matched in lower case. Names that carry their own steps are parsed by pattern: 'claim submission (<test data>)'
and the COC names, e.g. 'coc rejected (submitted > resubmitted)'.
"""
import re

from utils.request_mapper import request_mapper as mappers
from utils.request_mapper.request_mapper import DefaultAbstractRequest, coc_request
from utils.template_generator.requests_name_enums import RequestsName as Name

REQUEST_MAPPERS = {name.value: mapper for name, mapper in (
    # Person Register
    (Name.person_register, mappers.PersonRegister),
    (Name.person_register_tpa, mappers.PersonRegisterTPA),
    (Name.person_register_resubmission, mappers.PersonRegisterResubmission),
    # Prior Request
    (Name.prior_request, mappers.PriorRequest),
    (Name.prior_request_to_tpa, mappers.PriorRequestToTPA),
    (Name.prior_request_resubmission, mappers.PriorRequestResubmission),
    (Name.prior_request_zipped, mappers.PriorRequestZipped),
    (Name.prior_request_greater_than_6MB, mappers.PriorRequestGreaterThan6MB),
    (Name.prior_request_multiple_xmls, mappers.PriorRequestMultipleXmls),
    # Prior Authorization
    (Name.prior_authorization, mappers.PriorAuthorization),
    (Name.prior_authorization_tpa, mappers.PriorAuthorizationTPA),
    (Name.prior_authorization_prescription, mappers.PriorAuthorizationPrescription),
    (Name.prior_authorization_cancellation, mappers.PriorAuthorizationCancellation),
    (Name.prior_authorization_extension, mappers.PriorAuthorizationExtension),
    (Name.prior_authorization_eligibility, mappers.PriorAuthorizationEligibility),
    (Name.prior_authorization_large, mappers.PriorAuthorizationLarge),
    # Claim Submission
    (Name.claim_submission, mappers.ClaimSubmission),
    (Name.claim_submission_multiple_activities, mappers.ClaimSubmissionMultipleActivities),
    (Name.claim_submission_self_pay, mappers.ClaimSubmissionSelfPay),
    (Name.claim_submission_to_tpa, mappers.ClaimSubmissionToTPA),
    (Name.claim_submission_multiple_claims, mappers.ClaimSubmissionMultipleClaims),
    (Name.claim_submission_multiple_claims_zipped, mappers.ClaimSubmissionMultipleClaimsZipped),
    (Name.claim_submission_resubmission, mappers.ClaimResubmission),
    (Name.claim_submission_second_resubmission, mappers.ClaimSecondResubmission),
    (Name.claim_resubmission_consultation, mappers.ClaimResubmissionConsultation),
    (Name.claim_resubmission_consultation_no_remittance, mappers.ClaimResubmissionConsultationNoRemittance),
    (Name.claim_resubmission_to_takeback, mappers.ClaimResubmissionToTakeBack),
    (Name.claim_resubmission_no_remittance, mappers.SecondClaimNoRemittance),
    # Claim Checker
    (Name.claim_checker, mappers.ClaimChecker),
    (Name.claim_checker_no_prior_authorization, mappers.ClaimCheckerNoPriorAuthorization),
    (Name.claim_checker_resubmission, mappers.ClaimCheckerResubmission),
    (Name.claim_checker_no_remittance, mappers.ClaimCheckerNoRemittance),
    (Name.claim_checker_consultation_no_remittance, mappers.ClaimCheckerConsultationNoRemittance),
    (Name.claim_checker_self_pay, mappers.ClaimCheckerSelfPay),
    (Name.claim_checker_multiple_claims_zipped, mappers.ClaimCheckerMultipleClaimsZipped),
    (Name.claim_checker_second_resubmission, mappers.ClaimCheckerSecondResubmission),
    (Name.person_corrected_claim_checker, mappers.PersonCorrectedClaimChecker),
    # Remittance Advice
    (Name.remittance_advice, mappers.RemittanceAdvice),
    (Name.remittance_advice_tpa, mappers.RemittanceAdviceTPA),
    (Name.remittance_advice_multiple_activities, mappers.RemittanceAdviceMultipleActivities),
    (Name.remittance_advice_multiple_claims, mappers.RemittanceAdviceMultipleClaims),
    (Name.remittance_advice_haad_claim, mappers.RemittanceAdviceHAADClaim),
    (Name.second_remittance_advice, mappers.SecondRemittanceAdvice),
    (Name.third_remittance_advice, mappers.ThirdRemittanceAdvice),
    (Name.second_remittance_after_tkbk, mappers.SecondRemittanceAdviceAfterTKBK),
    (Name.second_remittance_no_claim_resubmission, mappers.SecondRemittanceNoClaimResubmission),
    # Cost Submission
    (Name.cost_submission, mappers.CostSubmission),
    (Name.cost_submission_multiple_claims, mappers.CostSubmissionMultipleClaims),
    (Name.cost_submission_zipped, mappers.CostSubmissionZipped),
    (Name.cost_resubmission, mappers.CostResubmission),
    # Pay for Quality
    (Name.pay_for_quality, mappers.PayForQuality),
    # SOAP chains sent as users created over MDM
    (Name.mdm_person_register, mappers.MdmPersonRegister),
    (Name.mdm_prior_request, mappers.MdmPriorRequest),
    (Name.mdm_prior_authorization, mappers.MdmPriorAuthorization),
    (Name.mdm_claim_submission, mappers.MdmClaimSubmission),
    (Name.mdm_remittance_advice, mappers.MdmRemittanceAdvice),
    # MDM REST
    (Name.mdm_bulk_users_insert, mappers.MdmBulkUsersInsert),
    (Name.mdm_useradd, mappers.MdmUserAdd),
    (Name.mdm_useradd_batch, mappers.MdmUserAddBatch),
    (Name.mdm_useradd_payer, mappers.MdmUserAddPayer),
    (Name.mdm_useradd_provider, mappers.MdmUserAddProvider),
    (Name.mdm_licenseadd, mappers.MdmLicenseAdd),
    (Name.mdm_licenseremove, mappers.MdmLicenseRemove),
    (Name.mdm_licenserevoke, mappers.MdmLicenseRevoke),
    (Name.mdm_reset, mappers.MdmReset),
    (Name.mdm_userremove, mappers.MdmUserRemove),
    (Name.mdm_userrevoke, mappers.MdmUserRevoke),
    (Name.mdm_licenseadd_removed_user, mappers.MdmLicenseAddRemovedUser),
    (Name.mdm_licenseadd_revoked_user, mappers.MdmLicenseAddRevokedUser),
    (Name.mdm_reset_removed_user, mappers.MdmResetRemovedUser),
    (Name.mdm_reset_revoked_user, mappers.MdmResetRevokedUser),
    (Name.mdm_licenseremove_removed_license, mappers.MdmLicenseRemoveRemovedLicense),
)}

# Only ever run from the Assertion tab: the only place these mappers are built.
ASSERTION_MAPPERS = {name.value: mapper for name, mapper in (
    (Name.search_transactions, mappers.SearchTransactions),
    (Name.get_new_transactions, mappers.GetNewTransactions),
    (Name.download_transaction, mappers.DownloadTransaction),
    (Name.set_transaction_downloaded, mappers.SetTransactionDownloaded),
    (Name.get_new_prior_authorization, mappers.GetNewPriorAuthorizationTransactions),
    (Name.reconciliation_transaction, mappers.Reconciliation),
    (Name.get_person_insurance_history, mappers.GetPersonInsuranceHistory),
)}

# 'claim submission (<test data>)': the text in brackets is the claim's test data, before the row's own.
_CLAIM_SUBMISSION_WITH_DATA = re.compile(rf'{Name.claim_submission.value} \((.+)\)', re.IGNORECASE)


def do_requests(under_test_request, prerequisites):
    mapper = REQUEST_MAPPERS.get(under_test_request.lower())
    if mapper:
        return mapper(prerequisites=prerequisites)
    if match := _CLAIM_SUBMISSION_WITH_DATA.match(under_test_request):
        return mappers.PreconditionClaimSubmission(prerequisites, claim_test_data=match.group(1))
    if coc := coc_request(under_test_request, prerequisites):
        return coc
    return DefaultAbstractRequest(prerequisites=prerequisites, request_name=under_test_request)


def do_assertion_requests(under_test_request, prerequisites):
    mapper = ASSERTION_MAPPERS.get(under_test_request.lower())
    if mapper:
        return mapper(prerequisites=prerequisites)
    return DefaultAbstractRequest(prerequisites=prerequisites, request_name=under_test_request)


def do_precondition_requests(under_test_request, lines):
    """The transaction an Assertion-tab request runs first: the last line of its Precondition column. It may be
    another Assertion-tab request (e.g. Set Transaction Downloaded before Search Transactions), which takes `lines`
    (the lines above) as its own newline-separated list, or any other transaction, which takes them as its
    Precondition entries."""
    lines = [line.strip() for line in lines or [] if line.strip()]
    request = do_assertion_requests(under_test_request, "\n".join(lines) or None)
    if isinstance(request, DefaultAbstractRequest):
        return do_requests(under_test_request, ";".join(lines) or None)
    return request
