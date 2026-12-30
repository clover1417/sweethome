class Mintop < Formula
  desc "Terminal task manager and resource monitor"
  homepage "https://github.com/clover1417/mintop"
  version "0.1.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/clover1417/mintop/releases/download/v#{version}/mintop-#{version}-macos-aarch64.tar.gz"
      sha256 "028b99df1aefc25cff4657ea7d7ad71017e03721aa014108bf8c03627ba21a9a"
    end
    on_intel do
      url "https://github.com/clover1417/mintop/releases/download/v#{version}/mintop-#{version}-macos-x86_64.tar.gz"
      sha256 "ef5afea1dfff07efcbf6be7f7ce59d178a0b6a20484d414548e82db73e40e08c"
    end
  end

  def install
    bin.install "mintop"
    doc.install "THIRD-PARTY.txt"
  end
end
