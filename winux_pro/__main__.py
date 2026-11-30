import argparse

from . import __version__, core


def main():
    parser = argparse.ArgumentParser(description="Winux Pro Windows application manager")
    parser.add_argument("--version", action="version", version=f"Winux Pro {__version__}")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--recharge", action="store_true", help="check the Soda release catalog")
    mode.add_argument("--check-ui", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.recharge:
        try:
            print(core.recharge())
        except Exception as error:
            parser.exit(1, f"Recharge failed: {error}\n")
        return 0
    from .app import Gdk, Gtk, Winux
    if not Gtk.init_check() or Gdk.Display.get_default() is None:
        parser.exit(1, "Winux Pro needs an active graphical display.\n")
    return Winux(smoke=args.check_ui).run([])


if __name__ == "__main__":
    raise SystemExit(main())
