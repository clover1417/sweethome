<img src="docs/banner.jpg" alt="Circular dependency detected. Welcome to Sweet Home Alabama.">

# sweethome

Every package in here is related to every other package in here.

This is the package repository for the apps I make. A normal one has thousands of packages from people who have never met. These all have the same parent. I'd rather not draw the family tree, it comes out as a straight line.

Add it once and your package manager keeps my apps updated like everything else. On a mac this technically makes it Sweet Homebrew Alabama. Yes, I renamed an entire repository for that sentence.

## What's in it

| App | What it's for | Package |
| --- | --- | --- |
| [glim](https://github.com/clover1417/glim) | Point at an English word anywhere on screen and see what it means in Vietnamese | `glim-dictionary` |
| [mintop](https://github.com/clover1417/mintop) | Find out which app is using your GPU memory | `mintop` |
| [resa](https://github.com/clover1417/resa) | Block stinky ads in every app that uses the system proxy | `resa`. On linux the window is a separate package, `resa-desktop` |
| [lunar and solar](https://github.com/clover1417/lunisolar) | View, play and edit media, capture and record the screen. Linux only | `lunar-media`, `solar`. Arch wants [every part by name](https://github.com/clover1417/lunisolar#install) |

An app shows up here after its first release. Can't find one of these? Then it isn't out yet.

## Linux

```sh
curl -fsSL https://raw.githubusercontent.com/clover1417/sweethome/main/setup.sh | sudo bash
```

Works with apt, dnf, zypper and pacman on x86_64 and ARM64. It only adds the repository and its key. Installing something is up to you.

You should read a script before you run it as root, mine too. [Here it is](setup.sh), a few screens long. The only key it accepts is this one:

```text
7D2E A9B1 09AA 2F88 BCB8  A5CC 8DA9 979C 3F77 576C
```

Then install and update as usual:

| Your system | Install | Update |
| --- | --- | --- |
| debian, ubuntu, mint | `sudo apt install mintop` | `sudo apt update && sudo apt upgrade` |
| fedora | `sudo dnf install mintop` | `sudo dnf upgrade` |
| opensuse | `sudo zypper install mintop` | `sudo zypper update` |
| arch, cachyos | `sudo pacman -Syu mintop` | `sudo pacman -Syu` |

Not in the table? Every app also has a portable build on its release page. Those don't update themselves, so check back now and then.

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

If you ever uninstall resa, run `resa cleanup` first and `brew uninstall resa` after. Homebrew can't do that part for you, and without it your mac keeps looking for a proxy that isn't there anymore.

I don't pay apple for a developer account, so these builds aren't notarized. Homebrew still checks every download against the checksum published here.

## Windows

With [scoop](https://scoop.sh):

```powershell
scoop bucket add sweethome https://github.com/clover1417/sweethome
scoop install sweethome/mintop
```

Scoop runs resa's cleanup for you when you uninstall it.

Prefer a normal installer? Take the `.exe` from the app's release page.

## Something broke?

If something won't install or update, [open an issue here](https://github.com/clover1417/sweethome/issues). Tell me your distro and paste the full message, even the boring parts. Bugs in an app go to that app's own repository.

How an app gets in here in the first place is in [RELEASING.md](RELEASING.md).

## License

[MIT](LICENSE). Take it if you want one of these for your own apps.

The sign up top is real. [Famartin photographed it](https://commons.wikimedia.org/wiki/File:2016-03-22_20_57_36_%22Welcome_to_Sweet_Home_Alabama%22_sign_along_eastbound_Interstate_10_entering_Mobile_County,_Alabama_from_Jackson_County,_Mississippi.jpg) on Interstate 10 one night. I cropped it and added the line about the circular dependency. The picture with my change is [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
