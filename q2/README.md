# HW5 Problem 2: EC2 Deployment

## Deployment Details
* **EC2 Public IP:** 3.27.129.71
* **IAM Role ARN:** arn:aws:iam::401441562328:role/ee547EC2ArxivApiRole
* **Deployment Method:** Deployed using **Docker** in detached mode (`docker run -d`).

## Issues Encountered & Resolutions
* **Issue:** Encountered a "Permission denied (publickey)" and "bad permissions" error when trying to `scp` files to the EC2 instance from a WSL (Windows Subsystem for Linux) environment. The `.pem` private key was stored in a mounted Windows directory (`/mnt/d/...`), which forces `0777` permissions. SSH strictly rejects private keys that are too open and accessible by others.
* **Resolution:** Copied the `.pem` file into the native Linux filesystem within WSL (`~/.ssh/` directory) and strictly restricted its permissions using `chmod 400 ~/.ssh/ee547.pem`. After securing the key, both `scp` and `ssh` commands connected successfully.