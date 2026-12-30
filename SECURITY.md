# Security

Packages from here get installed as root. If you find a way to abuse that, please tell me privately first. Open the **Security** tab of this repository and choose **Report a vulnerability**. Only you and I will see it.

I especially want to hear about these:

- a way to publish something without my approval, or something other than the file that was tested
- a package manager accepting a file from here with a wrong or missing signature
- `setup.sh` trusting a key other than the one in the [README](README.md#linux), or changing more than it says
- any sign that a signing key got out

The key on github is a short-lived one. If it leaks, I'll revoke it and sign everything again with the next one, and then you'd have to run setup once more (I'll put that at the top of the README). If the main key ever leaks, I'll stop publishing, and the same place will tell you how to remove it from your system.

For a problem in one of the apps, use the **Security** tab of that app.
