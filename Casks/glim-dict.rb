cask "glim-dict" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.1"
  sha256 arm:   "b77301a1bba68d31aace736e82700ec8c8f526d87d261af80e9687a5179f7714",
         intel: "b54ad0ddb7614f435322e92c3fb800fd0780f243f1cc4ae9379966829da618fb"

  url "https://github.com/clover1417/glim/releases/download/v#{version}/Glim-macOS-#{arch}.zip"
  name "Glim"
  desc "English to Vietnamese screen dictionary"
  homepage "https://github.com/clover1417/glim"

  depends_on macos: :sonoma

  app "Glim.app"
end
