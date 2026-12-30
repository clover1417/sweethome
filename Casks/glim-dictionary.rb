cask "glim-dictionary" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.0"
  sha256 arm:   "9122f67974255ea3aa0685252b662d66c546836e1c0e06dbc0ddb6ef9a54d947",
         intel: "ee7901b9fc43261294905ee59ba3c5c70143a51ee45b4c9fd9aa4fec90ae877b"

  url "https://github.com/clover1417/glim/releases/download/v#{version}/Glim-macOS-#{arch}.zip"
  name "Glim"
  desc "English to Vietnamese screen dictionary"
  homepage "https://github.com/clover1417/glim"

  depends_on macos: :sonoma

  app "Glim.app"
end
