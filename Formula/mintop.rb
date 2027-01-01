class Mintop < Formula
  desc "Terminal task manager and resource monitor"
  homepage "https://github.com/clover1417/mintop"
  version "0.2.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/clover1417/mintop/releases/download/v#{version}/mintop-#{version}-macos-aarch64.tar.gz"
      sha256 "5a40428fb7c6dd34abf21226d4a3c117342dbf12ca3f16bfc7d070ac4d246781"
    end
    on_intel do
      url "https://github.com/clover1417/mintop/releases/download/v#{version}/mintop-#{version}-macos-x86_64.tar.gz"
      sha256 "a48ecf725ff2713d40c81b59e43b811e7a38d3fc7e8bddaffc80d1e07245bf22"
    end
  end

  def install
    bin.install "mintop"
    doc.install "THIRD-PARTY.txt"
  end
end
