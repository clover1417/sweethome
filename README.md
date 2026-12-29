<img src="docs/banner.jpg" alt="Circular dependency detected. Welcome to Sweet Home Alabama.">

# sweethome

Every package in here is related to every other package in here.

In a normal package repository you get a few thousand strangers who have never met, politely depending on each other. This one is a family. They all have the same parent. One parent, and we don't talk about how that worked. They grew up in the same house, they share one key to the front door, and at night they fight over the same four gigabytes of video memory.

Glim is the eldest, and used to live alone in a repository across the street. mintop is the nosy one, who knows what everybody is eating and how many megabytes of it. Lunar and Solar are the twins. Resa eats ads at the dinner table with its mouth open, and nobody has managed to make it stop. I tried drawing the family tree once, and it came out as a straight line. If you're from Alabama, you're probably wondering what the problem is.

You move in once. After that apt, dnf, zypper, pacman, Homebrew or Scoop knows where my apps live and keeps them updated along with everything else, and you never have to think about me again. On a Mac this technically makes it Sweet Homebrew Alabama, and yes, I renamed an entire repository for that sentence.

## Meet the family

| App | What it's for | Package |
| --- | --- | --- |
| [Glim](https://github.com/clover1417/glim) | Point at an English word anywhere on screen and see what it means in Vietnamese | `glim-dictionary` |
| [mintop](https://github.com/clover1417/mintop) | Find out which app is sitting on your GPU memory | `mintop` |
| [Resa](https://github.com/clover1417/resa) | Block stinky ads in every app that uses the system proxy | `resa`. On Linux the window is a separate package, `resa-desktop` |
| [Lunar and Solar](https://github.com/clover1417/lunisolar) | View, play and edit media, capture and record the screen. Linux only | `lunar-media`, `solar`. Arch wants [every part by name](https://github.com/clover1417/lunisolar#install) |

An app only moves in after its first release. If you try to install one of them and nobody answers, it's still upstairs getting dressed.

## Moving in on Linux

```sh
curl -fsSL https://raw.githubusercontent.com/clover1417/sweethome/main/setup.sh | sudo bash
```

That works with apt, dnf, zypper and pacman, on x86_64 and ARM64. It adds one repository and one signing key, tells you the command for installing an app, and then it stops talking. Nothing gets installed that you didn't ask for.

Now, somebody on the internet just asked you to run a script as root and told you you're family. That deserves a look first. [The whole script](setup.sh) fits on a few screens, so read it with your coffee, I'll wait. The only key it accepts is this one:

```text
7D2E A9B1 09AA 2F88 BCB8  A5CC 8DA9 979C 3F77 576C
```

After that there's nothing new to learn. You install and update things the way you always have:

| Your system | Install | Update |
| --- | --- | --- |
| Debian, Ubuntu, Mint | `sudo apt install mintop` | `sudo apt update && sudo apt upgrade` |
| Fedora | `sudo dnf install mintop` | `sudo dnf upgrade` |
| openSUSE | `sudo zypper install mintop` | `sudo zypper update` |
| Arch, CachyOS | `sudo pacman -Syu mintop` | `sudo pacman -Syu` |

If your distro isn't in there, every app also has a portable build on its own release page. It runs just fine, it only lives by itself, so you're the one who has to remember to update it.

And if you installed Glim back when it had a repository of its own, relax, that one keeps working. Setup recognises it and won't add a second copy.

### Moving out

No hard feelings. It happens.

```sh
curl -fsSL https://raw.githubusercontent.com/clover1417/sweethome/main/setup.sh | sudo bash -s -- --remove
```

The repository and the key go away, and the apps you installed stay until you remove them. You get to keep the kids.

## macOS

```sh
brew tap clover1417/sweethome https://github.com/clover1417/sweethome
brew install mintop
```

Resa needs a little more care on the way out. Run `resa cleanup` first and `brew uninstall resa` after. The cleanup puts your proxy settings back and removes the certificate, and Homebrew has no way of running it for you. Please don't skip it. Leftover proxy settings are a terrible way to find out what your evening is going to be about.

I don't pay Apple for a developer account, so these builds aren't notarized. What you get in its place is Homebrew checking every download against the checksum published here.

## Windows

You'll want [Scoop](https://scoop.sh) for this:

```powershell
scoop bucket add sweethome https://github.com/clover1417/sweethome
scoop install sweethome/mintop
```

Scoop is the well behaved one when it comes to Resa. It runs the cleanup by itself when you uninstall.

And if all you want is a normal installer with a Next button, take the `.exe` from the app's release page. Nobody here will judge you.

## Something broke?

If an app misbehaves, go and tell that app, because it's the only one who can do anything about it. If an app won't install or won't update, that one's on the house, so [tell me here](https://github.com/clover1417/sweethome/issues). Bring the name of your distro and the full message, including the boring parts. The boring parts are usually where it is.

How an app gets from its own repository into this one is written down in [RELEASING.md](RELEASING.md).

## License

[MIT](LICENSE). If you want a house like this for your own apps, take the blueprints.

The sign up top is real. [Famartin photographed it](https://commons.wikimedia.org/wiki/File:2016-03-22_20_57_36_%22Welcome_to_Sweet_Home_Alabama%22_sign_along_eastbound_Interstate_10_entering_Mobile_County,_Alabama_from_Jackson_County,_Mississippi.jpg) one night on Interstate 10, and I cropped it and added the bad news. That picture, bad news included, is [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
