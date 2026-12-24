-- Moves the COC's validity date by :days (default 2 back) from the date the details enquiry returned.
-- Only the latest row for the reference number (by CreatedOn) is changed.
-- param coc_ref       = {{VAR.coc_ref}}
-- param validity_date = {{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate}}
-- param days          = -30
-- expect_rows 1
UPDATE HIB_Common_COC.COCMain
SET    ValidityDate = DATEADD(dd, :days, :validity_date)
SET    UpdatedOn = DATEADD(dd, :days, UpdatedOn)
SET    CreatedOn = DATEADD(dd, :days, CreatedOn)
WHERE  ReferenceNumber = :coc_ref
  AND  CreatedOn = (SELECT MAX(CreatedOn) FROM HIB_Common_COC.COCMain WHERE ReferenceNumber = :coc_ref)


UPDATE HIB_Common_COC.COCDetails
SET    PolicyExpiryDate = DATEADD(dd, :days, PolicyExpiryDate)
SET    UpdatedOn = DATEADD(dd, :days, UpdatedOn)
SET    CreatedOn = DATEADD(dd, :days, CreatedOn)
WHERE  ReferenceNumber = :coc_ref
  AND  CreatedOn = (SELECT MAX(CreatedOn) FROM HIB_Common_COC.COCDetails WHERE ReferenceNumber = :coc_ref)