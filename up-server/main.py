from base64 import b64encode
from hashlib import sha256
from mimetypes import guess_extension

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from PIL import ExifTags, Image, UnidentifiedImageError
from pillow_heif import register_heif_opener

register_heif_opener()
app = FastAPI()


def _json_safe(value):
    if isinstance(value, bytes):
        return {"base64": b64encode(value).decode("ascii")}
    if isinstance(value, (tuple, list)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _exif_text(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _gps_coordinate(values, reference, positive_reference, negative_reference):
    if not isinstance(values, (tuple, list)) or len(values) != 3:
        return None
    if isinstance(reference, bytes):
        reference = reference.decode("ascii", errors="ignore")
    reference = str(reference).upper()
    if reference not in (positive_reference, negative_reference):
        return None
    try:
        degrees, minutes, seconds = (float(value) for value in values)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    coordinate = degrees + minutes / 60 + seconds / 3600
    return -coordinate if reference == negative_reference else coordinate


def _extract_location(exif):
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    latitude = _gps_coordinate(
        gps.get(ExifTags.GPS.GPSLatitude),
        gps.get(ExifTags.GPS.GPSLatitudeRef),
        "N",
        "S",
    )
    longitude = _gps_coordinate(
        gps.get(ExifTags.GPS.GPSLongitude),
        gps.get(ExifTags.GPS.GPSLongitudeRef),
        "E",
        "W",
    )
    if latitude is None or longitude is None:
        return None

    location = {"latitude": latitude, "longitude": longitude}
    altitude = gps.get(ExifTags.GPS.GPSAltitude)
    if altitude is not None:
        try:
            altitude_meters = float(altitude)
            altitude_reference = gps.get(ExifTags.GPS.GPSAltitudeRef, 0)
            if isinstance(altitude_reference, bytes):
                altitude_reference = int.from_bytes(altitude_reference, "big")
            if int(altitude_reference) == 1:
                altitude_meters = -altitude_meters
        except (TypeError, ValueError, ZeroDivisionError):
            pass
        else:
            location["altitude_meters"] = altitude_meters
    return location


@app.get("/")
async def root():
    return {"message": "Hello World"}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/metadata")
async def image_metadata(
    file: UploadFile = File(...),
    owner: str | None = Form(default=None),
):
    digest = sha256()
    while chunk := await file.read(1024 * 1024):
        digest.update(chunk)
    await file.seek(0)

    try:
        with Image.open(file.file) as image:
            image_exif = image.getexif()
            date_taken = (
                image_exif.get(ExifTags.Base.DateTimeOriginal)
                or image_exif.get(ExifTags.Base.DateTimeDigitized)
                or image_exif.get(ExifTags.Base.DateTime)
            )
            camera_parts = (
                _exif_text(image_exif.get(ExifTags.Base.Make)),
                _exif_text(image_exif.get(ExifTags.Base.Model)),
            )
            camera = " ".join(part for part in camera_parts if part) or None
            image_format = image.format
            mime_type = Image.MIME.get(image_format)
            extension = guess_extension(mime_type) if mime_type else None
            if extension is None:
                extension = next(
                    (
                        ext
                        for ext, registered_format in Image.registered_extensions().items()
                        if registered_format == image_format
                    ),
                    None,
                )
            exif = {
                ExifTags.TAGS.get(tag, str(tag)): _json_safe(value)
                for tag, value in image_exif.items()
            }
            return {
                "filename": file.filename,
                "original_filename": file.filename,
                "owner": owner,
                "size_bytes": file.size,
                "sha256": digest.hexdigest(),
                "format": image_format,
                "mime_type": mime_type,
                "extension": extension,
                "width": image.width,
                "height": image.height,
                "mode": image.mode,
                "exif": exif,
                "location": _extract_location(image_exif),
                "date_taken": _exif_text(date_taken),
                "camera": camera,
                "creator": _exif_text(image_exif.get(ExifTags.Base.Artist)),
            }
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
    ) as exc:
        raise HTTPException(
            status_code=415,
            detail="Uploaded file is not a supported image",
        ) from exc

