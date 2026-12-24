-- Moves the COC's validity date by :days (default 30 back) from the date the details enquiry returned.
-- Also moves the COC details' policy expiry date by :days. Only the latest row for the reference number
-- (by CreatedOn) is changed in each table.
-- param coc_ref       = {{VAR.coc_ref}}
-- param validity_date = {{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate}}
-- param days          = -30
-- expect_rows 1
UPDATE HIB_Common_COC.COCMain
SET    ValidityDate = DATEADD(dd, :days, :validity_date),
UpdatedOn = DATEADD(dd, :days, UpdatedOn),
CreatedOn = DATEADD(dd, :days, CreatedOn)
WHERE  ReferenceNumber = :coc_ref
  AND  CreatedOn = (SELECT MAX(CreatedOn) FROM HIB_Common_COC.COCMain WHERE ReferenceNumber = :coc_ref);


UPDATE HIB_Common_COC.COCDetails
SET    PolicyExpiryDate = DATEADD(dd, :days, PolicyExpiryDate),
UpdatedOn = DATEADD(dd, :days, UpdatedOn),
CreatedOn = DATEADD(dd, :days, CreatedOn)
WHERE  ReferenceNumber = :coc_ref
  AND  CreatedOn = (SELECT MAX(CreatedOn) FROM HIB_Common_COC.COCDetails WHERE ReferenceNumber = :coc_ref);