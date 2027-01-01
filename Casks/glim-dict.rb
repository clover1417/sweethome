cask "glim-dict" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.3"
  sha256 arm:   "76153d32802fad7d1181509fe862bcd631ade6da7eae8578c7f586d315d104a0",
         intel: "8216f9c720d82481c830713619990e4fc9d86c8fc1d72863a2d3929e9692a2aa"

  url "https://github.com/clover1417/glim/releases/download/v#{version}/Glim-macOS-#{arch}.zip"
  name "Glim"
  desc "English to Vietnamese screen dictionary"
  homepage "https://github.com/clover1417/glim"

  depends_on macos: :sonoma

  app "Glim.app"
end
