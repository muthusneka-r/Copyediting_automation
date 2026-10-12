$localPath = [System.IO.Path]::Combine($env:USERPROFILE, ".office-addin-dev-certs", "localhost.crt")
$localCert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($localPath)

# Add to CurrentUser My
$store = [System.Security.Cryptography.X509Certificates.X509Store]::new(
    [System.Security.Cryptography.X509Certificates.StoreName]::My,
    [System.Security.Cryptography.X509Certificates.StoreLocation]::CurrentUser
)
$store.Open([System.Security.Cryptography.X509Certificates.OpenFlags]::ReadWrite)
$store.Add($localCert)
$store.Close()

Write-Host "Successfully added localhost cert to CurrentUser My store: $($localCert.Thumbprint)"
