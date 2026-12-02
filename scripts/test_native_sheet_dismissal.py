"""Compile the actual patched sheet-dismissal calculations and exercise drag bounds."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def source(root):
    sheet = (Path(root) / "submodules/Components/SheetComponent/Sources/SheetComponent.swift").read_text(encoding="utf-8")
    start = sheet.index("                let contentOffset =", sheet.index("if let initialVelocity = initialVelocity {"))
    end = sheet.index("                let transition = ContainedViewLayoutTransition.animated", start)
    calculations = sheet[start:end]
    return '''import Foundation
import CoreGraphics
struct ScrollView {
    var contentOffset = CGPoint.zero
    var contentInsetTop: CGFloat = 0
    var contentSize = CGSize(width: 100, height: 100)
    var frame = CGRect(x: 0, y: 0, width: 100, height: 100)
    var center = CGPoint(x: 50, y: 50)
    var contentInset: Insets { Insets(top: contentInsetTop) }
}
struct Insets { var top: CGFloat }
struct ContentView { var frame = CGRect.zero }
final class Sheet {
    var scrollView = ScrollView()
    var lockedDismissalBounds: CGRect?
    var isCentered = false
    var frame = CGRect(x: 0, y: 0, width: 400, height: 800)
    func calculate(initialVelocity: CGFloat) -> (CGFloat, CGFloat) {
        let contentView = ContentView()
''' + calculations + '''
        return (targetPosition, normalizedVelocity)
    }
}
let sheet = Sheet()
let resting = sheet.calculate(initialVelocity: 60)
assert(resting.0 == 56 && resting.1 == 10)
sheet.scrollView.contentOffset.y = -200
let longDrag = sheet.calculate(initialVelocity: 60)
assert(longDrag.0 == -144 && longDrag.1 == 0)
sheet.lockedDismissalBounds = .zero
let locked = sheet.calculate(initialVelocity: 60)
assert(locked.0 == 56 && locked.1 == 10)
sheet.isCentered = true
let centered = sheet.calculate(initialVelocity: 80)
assert(centered.0 == 850 && centered.1 == 0.1)
print("PASS actual sheet dismissal calculations, long drag lock and normalized spring velocity")
'''


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="duckgram-sheet-") as folder:
        swift = Path(folder) / "SheetDismissal.swift"
        executable = Path(folder) / "sheet-dismissal"
        swift.write_text(source(args.root), encoding="utf-8")
        subprocess.run(["xcrun", "swiftc", "-warnings-as-errors", str(swift), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)
