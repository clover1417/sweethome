cask "glim-dict" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.2"
  sha256 arm:   "c5ea7d696a80d1aff8e010b092a67019ef8070c258a0e15bd3c39b76d9733c87",
         intel: "cfb0d36dfc712cc8b7323093f715ea51587df50cff2a2d2500ef2193d3e7d294"

  url "https://github.com/clover1417/glim/releases/download/v#{version}/Glim-macOS-#{arch}.zip"
  name "Glim"
  desc "English to Vietnamese screen dictionary"
  homepage "https://github.com/clover1417/glim"

  depends_on macos: :sonoma

  app "Glim.app"
end
