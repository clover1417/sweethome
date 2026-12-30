<img src="docs/banner.jpg" alt="Circular dependency detected. Welcome to Sweet Home Alabama.">

# sweethome

Every package in here is related to every other package in here.

This is the package repository for the apps I make. A normal one has thousands of packages from people who have never met. These all have the same parent, and I'd rather not draw the family tree, because it comes out as a straight line.

You add it once. After that apt, dnf, zypper, pacman, Homebrew or Scoop knows where my apps are and updates them along with everything else you have. On a Mac this technically makes it Sweet Homebrew Alabama, and yes, I renamed an entire repository for that sentence.

## What's in it

| App | What it's for | Package |
| --- | --- | --- |
| [Glim](https://github.com/clover1417/glim) | Point at an English word anywhere on screen and see what it means in Vietnamese | `glim-dictionary` |
| [mintop](https://github.com/clover1417/mintop) | Find out which app is using your GPU memory | `mintop` |
| [Resa](https://github.com/clover1417/resa) | Block stinky ads in every app that uses the system proxy | `resa`. On Linux the window is a separate package, `resa-desktop` |
| [Lunar and Solar](https://github.com/clover1417/lunisolar) | View, play and edit media, capture and record the screen. Linux only | `lunar-media`, `solar`. Arch wants [every part by name](https://github.com/clover1417/lunisolar#install) |

An app gets added after its first release. If your package manager can't find one of these, it isn't out yet.

## Linux

```sh
curl -fsSL https://raw.githubusercontent.com/clover1417/sweethome/main/setup.sh | sudo bash
```

This works with apt, dnf, zypper and pacman, on x86_64 and ARM64. It adds one repository and one signing key, and prints the command for installing an app. It doesn't install any app by itself.

You should read a script before you run it as root, and that includes mine. [The whole thing](setup.sh) is a few screens long. The only key it accepts is this one:

```text
7D2E A9B1 09AA 2F88 BCB8  A5CC 8DA9 979C 3F77 576C
```

Then install and update as usual:

| Your system | Install | Update |
| --- | --- | --- |
| Debian, Ubuntu, Mint | `sudo apt install mintop` | `sudo apt update && sudo apt upgrade` |
| Fedora | `sudo dnf install mintop` | `sudo dnf upgrade` |
| openSUSE | `sudo zypper install mintop` | `sudo zypper update` |
| Arch, CachyOS | `sudo pacman -Syu mintop` | `sudo pacman -Syu` |

If your distro isn't in there, every app also has a portable build on its own release page. Those don't update themselves, so check back now and then.

To remove the repository and its key:

```sh
curl -fsSL https://raw.githubusercontent.com/clover1417/sweethome/main/setup.sh | sudo bash -s -- --remove
```

The apps you installed stay until you remove them.

## macOS

```sh
brew tap clover1417/sweethome https://github.com/clover1417/sweethome
brew install mintop
```

If you ever uninstall Resa, run `resa cleanup` first and `brew uninstall resa` after. The cleanup puts your proxy settings back and removes the certificate, and Homebrew can't run it for you. Without it your Mac keeps looking for a proxy that isn't there anymore.

I don't pay Apple for a developer account, so these builds aren't notarized. Homebrew does check every download against the checksum published here.

## Windows

With [Scoop](https://scoop.sh):

```powershell
scoop bucket add sweethome https://github.com/clover1417/sweethome
scoop install sweethome/mintop
```

Scoop runs Resa's cleanup for you when you uninstall it.

If you'd rather have a normal installer, take the `.exe` from the app's release page.

## Something broke?

If an app does something wrong, open an issue in that app's own repository. If it won't install or won't update, [open it here](https://github.com/clover1417/sweethome/issues). Include the name of your distro and the full message, even the boring parts, because that's usually where the answer is.

How an app gets from its own repository into this one is written down in [RELEASING.md](RELEASING.md).

## License

[MIT](LICENSE). Take it if you want one of these for your own apps.

The sign up top is real. [Famartin photographed it](https://commons.wikimedia.org/wiki/File:2016-03-22_20_57_36_%22Welcome_to_Sweet_Home_Alabama%22_sign_along_eastbound_Interstate_10_entering_Mobile_County,_Alabama_from_Jackson_County,_Mississippi.jpg) one night on Interstate 10, and I cropped it and added the line about the circular dependency. The picture, with my change, is [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
