-- Moves the COC's validity date by :days (default 2 back) from the date the details enquiry returned.
-- param coc_ref       = {{VAR.coc_ref}}
-- param validity_date = {{PRE_TEMPLATE.CocDetailsEnquiryResponse.COCResults[1].ValidityDate}}
-- param days          = -2
-- expect_rows 1
UPDATE HIB_Common_COC.COCMain
SET    ValidityDate = DATEADD(dd, :days, :validity_date)
WHERE  ReferenceNumber = :coc_ref