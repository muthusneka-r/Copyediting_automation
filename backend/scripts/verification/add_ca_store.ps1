$caPath = [System.IO.Path]::Combine($env:USERPROFILE, ".office-addin-dev-certs", "ca.crt")
$caCert = [System.Security.Cryptography.X509Certificates.X509Certificate2]::new($caPath)

# Add to CurrentUser CertificateAuthority (Intermediate)
$store = [System.Security.Cryptography.X509Certificates.X509Store]::new(
    [System.Security.Cryptography.X509Certificates.StoreName]::CertificateAuthority,
    [System.Security.Cryptography.X509Certificates.StoreLocation]::CurrentUser
)
$store.Open([System.Security.Cryptography.X509Certificates.OpenFlags]::ReadWrite)
$store.Add($caCert)
$store.Close()

Write-Host "Successfully added CA to CurrentUser CertificateAuthority store: $($caCert.Thumbprint)"
