class Resa < Formula
  desc "Desktop filtering proxy"
  homepage "https://github.com/clover1417/resa"
  version "0.1.0"
  license "MIT"
  depends_on :macos
  preserve_rpath

  on_macos do
    on_arm do
      url "https://github.com/clover1417/resa/releases/download/v#{version}/resa-#{version}-macos-aarch64.tar.gz"
      sha256 "902a1a84226ece2bb8bfe2f25d352786244dc5aeffeec3cc3171a8c78b100b34"
    end
    on_intel do
      url "https://github.com/clover1417/resa/releases/download/v#{version}/resa-#{version}-macos-x86_64.tar.gz"
      sha256 "1db5b0c70b4d23d9c2c4eedf4ea03f56622eb048875d895e8bdac7ecd5054107"
    end
  end

  def install
    libexec.install "Resa.app"
    bin.install_symlink libexec/"Resa.app/Contents/MacOS/resa-cli" => "resa"
    doc.install "THIRD-PARTY.txt"
  end

  def caveats
    <<~EOS
      Run resa gui to open the window.
      Before uninstalling, quit Resa and run resa cleanup.
      Otherwise the Resa Personal CA, proxy and login settings can remain.
    EOS
  end

  test do
    assert_equal "Resa #{version}", shell_output("#{bin}/resa --version").strip
  end
end
