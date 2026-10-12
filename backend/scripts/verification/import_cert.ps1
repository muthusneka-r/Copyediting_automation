$caPath = [System.IO.Path]::Combine($env:USERPROFILE, ".office-addin-dev-certs", "ca.crt")
$cert = Import-Certificate -FilePath $caPath -CertStoreLocation "cert:\CurrentUser\Root"
Write-Host "Imported cert subject:" $cert.Subject "thumbprint:" $cert.Thumbprint
