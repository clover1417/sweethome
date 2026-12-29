# homegrown

The place my apps come from. Add it once and your package manager installs them, updates them and forgets I was ever involved.

| App | What it's for | Package |
| --- | --- | --- |
| [Glim](https://github.com/clover1417/glim) | Point at an English word anywhere on screen and see what it means in Vietnamese | `glim-dictionary` |
| [mintop](https://github.com/clover1417/mintop) | Find out which app is sitting on your GPU memory | `mintop` |
| [Resa](https://github.com/clover1417/resa) | Block stinky ads in every app that uses the system proxy | `resa`. On Linux the window is a separate package, `resa-desktop` |
| [Lunar and Solar](https://github.com/clover1417/lunar-solar) | View, play and edit media, capture and record the screen. Linux only | `lunar-media`, `solar`. Arch wants [every part by name](https://github.com/clover1417/lunar-solar#install) |

An app shows up here after its first release.

## Linux

```sh
curl -fsSL https://raw.githubusercontent.com/clover1417/homegrown/main/setup.sh | sudo bash
```

It works with apt, dnf, zypper and pacman, on x86_64 and ARM64. It adds one repository and one signing key, tells you the command to install an app, and stops there. Nothing gets installed that you didn't ask for.

Running a script from the internet as root deserves a look first. [It fits on a few screens](setup.sh). The key it accepts is:

```text
7D2E A9B1 09AA 2F88 BCB8  A5CC 8DA9 979C 3F77 576C
```

Then, for example:

| Your system | Install | Update |
| --- | --- | --- |
| Debian, Ubuntu, Mint | `sudo apt install mintop` | `sudo apt update && sudo apt upgrade` |
| Fedora | `sudo dnf install mintop` | `sudo dnf upgrade` |
| openSUSE | `sudo zypper install mintop` | `sudo zypper update` |
| Arch, CachyOS | `sudo pacman -Syu mintop` | `sudo pacman -Syu` |

Another distro? Each app has a portable build on its own release page. That one you update yourself.

Already installed Glim from its own repository? It keeps working. Setup recognises it and won't add a second copy.

Changed your mind:

```sh
curl -fsSL https://raw.githubusercontent.com/clover1417/homegrown/main/setup.sh | sudo bash -s -- --remove
```

The repository and key go away. Apps you installed stay until you remove them.

## macOS

```sh
brew tap clover1417/homegrown https://github.com/clover1417/homegrown
brew install mintop
```

Removing Resa? Run `resa cleanup` first, then `brew uninstall resa`. The cleanup puts your proxy settings back and removes the certificate. Homebrew can't run it for you.

I don't pay Apple for a developer account, so these builds aren't notarized. Homebrew checks each download against the checksum published here.

## Windows

With [Scoop](https://scoop.sh):

```powershell
scoop bucket add homegrown https://github.com/clover1417/homegrown
scoop install homegrown/mintop
```

Here Scoop runs Resa's cleanup when you uninstall it.

Prefer a normal installer? Get the `.exe` from the app's release page.

## Something broke?

If an app misbehaves, tell that app. If it won't install or update, [tell me here](https://github.com/clover1417/homegrown/issues) with your distro and the full message.

How releases get in here is in [RELEASING.md](RELEASING.md).

## License

[MIT](LICENSE). If you want a repository like this for your own apps, take it.
