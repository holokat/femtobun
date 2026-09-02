#!/bin/zsh
set -euo pipefail

app_root="${0:A:h}"
cd "$app_root"

swift build -c release

output_root="$app_root/.build/apps"
mkdir -p "$output_root"

package_app() {
  local product="$1"
  local display_name="$2"
  local plist_name="$3"
  local bundle="$output_root/$display_name.app"

  mkdir -p "$bundle/Contents/MacOS"
  install -m 755 ".build/release/$product" "$bundle/Contents/MacOS/$product"
  install -m 644 "Packaging/$plist_name" "$bundle/Contents/Info.plist"
  codesign --force --sign - --timestamp=none "$bundle" >/dev/null
  print "$bundle"
}

package_app "BoulderbunFemtobun" "Boulderbun Femtobun" "BoulderbunFemtobun-Info.plist"
package_app "BoulderbunSwift" "Boulderbun Swift" "BoulderbunSwift-Info.plist"
package_app "BoulderbunCompare" "Boulderbun Compare" "BoulderbunCompare-Info.plist"
