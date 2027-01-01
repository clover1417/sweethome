class Mintop < Formula
  desc "Terminal task manager and resource monitor"
  homepage "https://github.com/clover1417/mintop"
  version "0.2.1"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/clover1417/mintop/releases/download/v#{version}/mintop-#{version}-macos-aarch64.tar.gz"
      sha256 "fa9d4d9c56f2bdf2ea960a3f5a94d1795a048b64f77ab9084a0a2f84aeb52936"
    end
    on_intel do
      url "https://github.com/clover1417/mintop/releases/download/v#{version}/mintop-#{version}-macos-x86_64.tar.gz"
      sha256 "ad01ba331c7fcbb9702bc3deae03be2e7ff05f837cee5cf523f50ec31f2492ef"
    end
  end

  def install
    bin.install "mintop"
    doc.install "THIRD-PARTY.txt"
  end
end
