# Security

Computers install what this repository signs, as root. If you see a way to abuse that, please tell me privately first: open the **Security** tab of this repository and choose **Report a vulnerability**. Only you and I can see it.

## What I want to hear about right away

- Something can be published without my approval, or without being the file that was tested.
- A package manager accepts a file from here with a wrong or missing signature.
- `setup.sh` trusts a key other than the one in the [README](README.md#linux), or changes more than it says.
- Any sign that the signing key got out.

If the key ever gets out, I'll stop publishing, say so at the top of the README and explain how to remove it from your system.

A problem in one app belongs in the **Security** tab of that app.
