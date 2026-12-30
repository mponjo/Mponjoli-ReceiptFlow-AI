"""Starts Mponjoli ReceiptFlow AI v2.1 on this computer."""
import json, logging, sys, threading, urllib.request, webbrowser

PORT = 8766
URL = f"http://127.0.0.1:{PORT}"


def main():
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    try:
        with urllib.request.urlopen(URL + "/api/health", timeout=2) as r:
            if json.load(r).get("app") == "receiptflow":
                print("ReceiptFlow is already running. Opening it in the browser.")
                webbrowser.open(URL)
                return 0
    except OSError:
        pass
    from app import ocr, server
    if not ocr.find_tesseract():
        print("Tesseract OCR haijapatikana / was not found. See SOMA_KWANZA.md, step 2.")
        return 2
    server.start()
    print(f"\n  Mponjoli ReceiptFlow AI v2.1\n  {URL}\n\n  Usifunge dirisha hili unapofanya kazi. / Keep this window open while you work.\n")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.2, webbrowser.open, [URL]).start()
    from waitress import serve
    serve(server.app, host="127.0.0.1", port=PORT, threads=6)


if __name__ == "__main__":
    sys.exit(main())
