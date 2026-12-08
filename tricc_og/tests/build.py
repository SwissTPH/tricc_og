import getopt
import gettext
import logging
import os
import sys
import gc
import re
import tempfile
from pathlib import Path
from urllib.parse import urlparse, parse_qs

try:
    import requests
except ImportError:
    requests = None

try:
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseDownload
    GOOGLE_AUTH_AVAILABLE = True
    GOOGLE_AUTH_IMPORT_ERROR = None
except ImportError as exc:
    GOOGLE_AUTH_AVAILABLE = False
    GOOGLE_AUTH_IMPORT_ERROR = exc

# set up logging to file
from tricc_og.models.lang import SingletonLangClass

# gettext.bindtextdomain('tricc', './locale/')
# gettext.textdomain('tricc')
langs = SingletonLangClass()


from tricc_og.strategies.input.drawio import DrawioStrategy
from tricc_og.strategies.input.medalcreator import MedalCStrategy
from tricc_og.strategies.input.yaml import YamlStrategy
from tricc_og.strategies.transform.unlooped import UnlooopStrategy

# from tricc_oo.serializers.medalcreator import execute

from tricc_og.strategies.export.xls_form import XLSFormStrategy
from tricc_og.strategies.export.xlsform_cht import XLSFormCHTStrategy
from tricc_og.strategies.export.xlsform_cht_hf import XLSFormCHTHFStrategy
from tricc_og.strategies.export.fhir_form import FHIRStrategy
from tricc_og.strategies.export.opensrp import OpenSRPStrategy
#from tricc_oo.strategies.output.xlsform_cdss import XLSFormCDSSStrategy
#from tricc_oo.strategies.output.xlsform_cht import XLSFormCHTStrategy


def setup_logger(
    logger_name,
    log_file,
    level=logging.INFO,
    formatting="[%(asctime)s] {%(pathname)s:%(lineno)d} %(levelname)s - %(message)s",
):
    l = logging.getLogger(logger_name)
    formatter = logging.Formatter(formatting)
    file_handler = logging.FileHandler(log_file, mode="w")
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    l.setLevel(level)
    l.addHandler(file_handler)


logger = logging.getLogger("default")

# set up logging to console
console = logging.StreamHandler()

# set a format which is simpler for console use
formatter = logging.Formatter("%(name)-12s: %(levelname)-8s %(message)s")
console.setFormatter(formatter)
# add the handler to the root logger
logging.getLogger("").addHandler(console)
logging.getLogger("").setLevel(logging.DEBUG)

LEVELS = {
    "d": logging.DEBUG,
    "w": logging.WARNING,
    "i": logging.INFO,
}


VALID_INPUT_EXTS = (".drawio", ".json", ".yaml", ".yml")


def print_help():
    print(
        "-i / --input file path, folder, or Google Drive file/folder URL "
        "(MANDATORY; comma-separated allowed)"
    )
    print("-o / --output directory")
    print("-D extra download/output directory (optional; defaults to -o)")
    print("-d display name ")
    print("-c code")
    print("-s L4 system/strategy (odk, cht, cc)")
    print("-I input strategy (default DrawioStrategy)")
    print("-O output strategy (default XLSFormStrategy)")
    print("-T transform strategy (default UnlooopStrategy)")
    print("-L / --lang define main lang")
    print("-h / --help print that menu")


def add_unique_files(files, new_paths):
    seen = {os.path.abspath(f) for f in files}
    for path in new_paths:
        abs_path = os.path.abspath(path)
        if abs_path not in seen:
            files.append(path)
            seen.add(abs_path)


def list_local_folder_files(folder_path, valid_exts=VALID_INPUT_EXTS):
    folder_path = os.path.abspath(folder_path)
    if not folder_path or not os.path.isdir(folder_path):
        return []
    folder_files = []
    for filename in os.listdir(folder_path):
        if filename.lower().endswith(valid_exts):
            folder_files.append(os.path.join(folder_path, filename))
    return sorted(folder_files)


def is_google_drive_url(url):
    return url.startswith("https://drive.usercontent.google.com/download?id=") or url.startswith(
        "https://drive.google.com/file/d/"
    )


def is_google_drive_folder_url(url):
    return (
        "https://drive.google.com/drive/folders/" in url
        or ("https://drive.google.com/drive/u/" in url and "/folders/" in url)
        or "https://drive.google.com/open?id=" in url
    )


def extract_google_drive_file_id(url):
    match = re.search(r"https://drive.usercontent.google.com/download\?id=([a-zA-Z0-9_-]+)", url)
    if match:
        return match.group(1)
    match = re.search(r"https://drive.google.com/file/d/([a-zA-Z0-9_-]+)", url)
    if match:
        return match.group(1)
    return None


def extract_google_drive_folder_id(url):
    match = re.search(r"https://drive.google.com/drive/folders/([a-zA-Z0-9_-]+)", url)
    if match:
        return match.group(1)
    match = re.search(r"https://drive.google.com/drive/u/\d+/folders/([a-zA-Z0-9_-]+)", url)
    if match:
        return match.group(1)
    parsed_url = urlparse(url)
    if parsed_url.netloc == "drive.google.com":
        folder_ids = parse_qs(parsed_url.query).get("id", [])
        if folder_ids:
            return folder_ids[0]
    return None


def _google_auth_paths():
    here = os.path.dirname(os.path.abspath(__file__))
    return [
        os.path.abspath(os.path.join(here, "..", "auth", "google.json")),
        os.path.abspath(os.path.join(here, "..", "..", "auth", "google.json")),
        os.path.abspath(os.path.join(here, "..", "..", "tricc_oo", "auth", "google.json")),
        os.path.abspath("/mnt/data/Development/tricc_oo/auth/google.json"),
    ]


def get_drive_service():
    if not GOOGLE_AUTH_AVAILABLE:
        logger.error(
            "Google Drive client libraries are not installed "
            f"({GOOGLE_AUTH_IMPORT_ERROR}). Install google-api-python-client "
            "and google-auth, or use an interpreter that has them."
        )
        return None
    for auth_path in _google_auth_paths():
        if os.path.exists(auth_path):
            credentials = service_account.Credentials.from_service_account_file(
                auth_path,
                scopes=["https://www.googleapis.com/auth/drive.readonly"],
            )
            logger.info(f"Using Google Drive service account: {auth_path}")
            return build("drive", "v3", credentials=credentials)
    logger.warning(
        "No auth/google.json found. Looked in: " + ", ".join(_google_auth_paths())
    )
    return None


def list_google_drive_folder_files(folder_id, drawio_only=True):
    try:
        service = get_drive_service()
        if service is None:
            logger.error(
                "Google Drive folder listing requires google-api-python-client "
                "plus auth/google.json (see previous error)."
            )
            return []
        files = []
        page_token = None
        while True:
            response = service.files().list(
                q=f"'{folder_id}' in parents and trashed=false",
                fields=(
                    "nextPageToken, "
                    "files(id, name, mimeType, shortcutDetails/targetId, shortcutDetails/targetMimeType)"
                ),
                pageSize=1000,
                pageToken=page_token,
                includeItemsFromAllDrives=True,
                supportsAllDrives=True,
            ).execute()
            files.extend(response.get("files", []))
            page_token = response.get("nextPageToken")
            if page_token is None:
                break
        expanded = []
        for file_item in files:
            mime_type = file_item.get("mimeType")
            if mime_type == "application/vnd.google-apps.folder":
                continue
            if mime_type == "application/vnd.google-apps.shortcut":
                target_id = file_item.get("shortcutDetails", {}).get("targetId")
                if not target_id:
                    continue
                try:
                    target_meta = (
                        service.files()
                        .get(fileId=target_id, fields="id,name,mimeType", supportsAllDrives=True)
                        .execute()
                    )
                    expanded.append(target_meta)
                except Exception as exc:
                    logger.warning(
                        f"Could not resolve shortcut {file_item.get('name', 'unknown')}: {exc}"
                    )
                continue
            expanded.append(file_item)
        if not drawio_only:
            return expanded
        return [f for f in expanded if f.get("name", "").lower().endswith(".drawio")]
    except Exception as exc:
        logger.error(f"Error listing Google Drive folder files: {exc}")
        return []


def download_google_drive_file(file_id, temp_dir, original_url=None):
    if not temp_dir:
        temp_dir = tempfile.gettempdir()
    os.makedirs(temp_dir, exist_ok=True)
    if GOOGLE_AUTH_AVAILABLE:
        try:
            service = get_drive_service()
            if service is None:
                raise RuntimeError("No service account auth available")
            file_metadata = (
                service.files()
                .get(fileId=file_id, fields="name,mimeType", supportsAllDrives=True)
                .execute()
            )
            filename = file_metadata.get("name", f"{file_id}")
            local_path = os.path.join(temp_dir, f"drive_{file_id}_{filename}")
            request = service.files().get_media(fileId=file_id, supportsAllDrives=True)
            with open(local_path, "wb") as handle:
                downloader = MediaIoBaseDownload(handle, request)
                done = False
                while not done:
                    status, done = downloader.next_chunk()
                    if status:
                        logger.debug(f"Download {int(status.progress() * 100)}%.")
            logger.info(f"Downloaded Google Drive file: {local_path}")
            return local_path
        except Exception as auth_error:
            logger.warning(f"Authenticated download failed: {auth_error}. Falling back to direct download.")
    if requests is None:
        logger.error("requests is not installed; cannot fall back to public Drive download")
        return None
    try:
        download_url = f"https://drive.google.com/uc?export=download&id={file_id}"
        response = requests.get(download_url, stream=True, timeout=30)
        if response.status_code != 200:
            logger.error(f"Failed to download Google Drive file. Status code: {response.status_code}")
            return None
        content_disposition = response.headers.get("Content-Disposition", "")
        filename_match = re.search(r'filename=["\']?([^"\']+)["\']?', content_disposition)
        filename = filename_match.group(1) if filename_match else f"{file_id}.drawio"
        local_path = os.path.join(temp_dir, f"drive_{file_id}_{filename}")
        with open(local_path, "wb") as handle:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    handle.write(chunk)
        logger.info(f"Downloaded Google Drive file via direct link: {local_path}")
        return local_path
    except Exception as exc:
        logger.error(f"Error downloading Google Drive file: {exc}")
        return None


def collect_input_files(in_filepath, download_dir=None):
    """Expand comma-separated files/folders/Drive URLs into a unique list of input files."""
    files = []
    temp_dir = download_dir or tempfile.gettempdir()
    for current_input in in_filepath.split(","):
        current_input = current_input.strip()
        if not current_input:
            continue
        if is_google_drive_folder_url(current_input):
            folder_id = extract_google_drive_folder_id(current_input)
            if not folder_id:
                logger.error(f"Could not extract folder ID from Google Drive URL: {current_input}")
                continue
            folder_files = list_google_drive_folder_files(folder_id, drawio_only=True)
            if not folder_files:
                logger.error(f"No .drawio files found (or folder inaccessible): {current_input}")
                continue
            logger.info(f"Found {len(folder_files)} .drawio file(s) in Drive folder.")
            for drive_file in folder_files:
                file_id = drive_file.get("id")
                if not file_id:
                    continue
                local_path = download_google_drive_file(file_id, temp_dir, current_input)
                if local_path:
                    add_unique_files(files, [local_path])
                else:
                    logger.warning(f"Failed to download {drive_file.get('name', file_id)}")
        elif is_google_drive_url(current_input):
            file_id = extract_google_drive_file_id(current_input)
            if not file_id:
                logger.error(f"Could not extract file ID from Google Drive URL: {current_input}")
                continue
            local_path = download_google_drive_file(file_id, temp_dir, current_input)
            if local_path:
                add_unique_files(files, [local_path])
            else:
                logger.error(f"Failed to download Google Drive file: {current_input}")
        elif os.path.isdir(current_input):
            folder_files = list_local_folder_files(current_input)
            if not folder_files:
                logger.warning(f"No matching files found in folder: {current_input}")
            else:
                logger.info(f"Found {len(folder_files)} file(s) in folder {current_input}")
                add_unique_files(files, folder_files)
        elif os.path.isfile(current_input) and current_input.lower().endswith(VALID_INPUT_EXTS):
            add_unique_files(files, [current_input])
        else:
            logger.warning(f"Skipping invalid input: {current_input}")
    return files


if __name__ == "__main__":
    gc.disable()

    system = "odk"
    in_filepath = None
    out_path = None
    code = None
    display = None
    debug_level = None
    trad = False
    main_lang_code = "en"
    download_dir = None
    input_strategy = "DrawioStrategy"
    output_strategy = "XLSFormStrategy"
    transform_strategy = "UnlooopStrategy"
    try:
        opts, args = getopt.getopt(
            sys.argv[1:],
            "hti:o:s:I:O:l:c:d:L:T:D:",
            ["input=", "output=", "lang=", "code=", "display=", "help", "trads"],
        )
    except getopt.GetoptError:
        print_help()
        sys.exit(2)
    for opt, arg in opts:
        if opt in ("-h", "--help"):
            print_help()
            sys.exit()
        elif opt in ("-i", "--input"):
            in_filepath = arg
        elif opt in ("-c", "--code"):
            code = arg
        elif opt in ("-d", "--display"):
            display = arg
        elif opt == "-o":
            out_path = arg
        elif opt == "-I":
            input_strategy = arg
        elif opt == "-O":
            output_strategy = arg
        elif opt == "-T":
            transform_strategy = arg
        elif opt == "-l":
            debug_level = arg
        elif opt in ("-t", "--trads"):
            trad = True
        elif opt in ("-L", "--lang"):
            main_lang_code = arg
        elif opt == "-D":
            download_dir = arg
    if in_filepath is None:
        print_help()
        sys.exit(2)

    # if debug_level is not None:
    #     setup_logger("default", "debug.log", LEVELS[debug_level])
    # elif "pydevd" in sys.modules:
    #     setup_logger("default", "debug.log", logging.DEBUG)
    # else:
    #     setup_logger("default", "debug.log", logging.INFO)
        
    setup_logger("default", "debug.log", logging.DEBUG)
    # A project folder (tricc.yaml): one build per intervention and output strategy,
    # written to {out}/{Strategy}/{intervention_id}/ (migration/17). -O overrides the
    # project's output_strategies.
    from tricc_og.runner import find_config, run_project

    if os.path.isdir(in_filepath) and find_config(in_filepath):
        explicit_output = any(opt == "-O" for opt, _ in opts)
        results = run_project(
            in_filepath,
            out_path or os.path.join(in_filepath, "output"),
            output_strategies=[output_strategy] if explicit_output else None,
            transform=transform_strategy,
        )
        for (strategy_name, intervention_id), status in results.items():
            print(f"{strategy_name:22} {intervention_id:24} {status}")
        sys.exit(0 if all(v == "ok" for v in results.values()) else 1)

    first_input = in_filepath.split(",")[0].strip()
    pre, ext = os.path.splitext(first_input)
    if out_path is None:
        out_path = os.path.dirname(pre) or "."
    if not download_dir:
        download_dir = out_path
    os.makedirs(out_path, exist_ok=True)
    strategy = globals()[input_strategy](in_filepath, code, display)
    files = collect_input_files(in_filepath, download_dir=download_dir)
    if not files:
        logger.error("No input files found")
        sys.exit(2)
        
    logger.info("Using import strategy {}".format(strategy.__class__))
    media_path = os.path.join(out_path, "media-tmp")
    #try:
    project = strategy.execute(files, media_path)
    #except Exception as e:
    #    logger.error(f"in strategy {input_strategy} failed with {e}")
    #    exit(-1)
    strategy = globals()[transform_strategy](project)
    logger.info("Using Transform strategy {}".format(strategy.__class__))
    strategy.execute()
    strategy = globals()[output_strategy](project, out_path, input_strategy)
    logger.info("Using export strategy {}".format(strategy.__class__))
    logger.info("update the node with basic information")
    # create constraints, clean name

    strategy.execute()

    if trad:
        langs.to_po_file("./trad.po")

    main_lang = gettext.translation("tricc", "./locales", languages=[main_lang_code])
    main_lang.install()
    langs.add_trad(main_lang_code, main_lang)
# fr =  gettext.translation('tricc', './locales' , languages=['fr'])
# fr.install()
# en =  gettext.translation('tricc', './locales' , languages=['en'])
# en.install()


# langs.add_trad('fr', fr)
# langs.add_trad('en', en)
