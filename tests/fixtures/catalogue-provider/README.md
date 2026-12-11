# Test catalogue provider

This folder is a test fixture of `tests/test_package.py`. It takes the place of the `cad-models` project for the `catalogue-lookup` contract.

The test copies this folder into a temporary folder. The test then writes `data/catalogue.sqlite` as an empty SQLite database, and sets the contract fingerprint of the extracted distribution to the SHA-256 digest of `scripts/search.py`.

The records of `data/catalogue.json` are test data. They are not copies of a source document.

The test `PackageTests.test_lookup_with_locally_verified_entry_outside_checkout` leaves the contract of the extracted distribution unchanged. That test writes the SHA-256 digest of `scripts/search.py` into the key `verified_entry_sha256` of the provider binding.
