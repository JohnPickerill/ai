import hashlib
from io import BytesIO
import unittest

from fastapi.testclient import TestClient
from PIL import ExifTags, Image
from PIL.TiffImagePlugin import IFDRational

from main import app


class ImageMetadataTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_extracts_image_metadata_and_sha256(self):
        image_file = BytesIO()
        Image.new("RGB", (3, 2), color="red").save(image_file, format="PNG")
        image_bytes = image_file.getvalue()

        response = self.client.post(
            "/metadata",
            files={"file": ("photo.bin", image_bytes, "application/octet-stream")},
            data={"owner": "alice"},
        )

        self.assertEqual(response.status_code, 200)
        metadata = response.json()
        self.assertEqual(metadata["filename"], "photo.bin")
        self.assertEqual(metadata["original_filename"], "photo.bin")
        self.assertEqual(metadata["owner"], "alice")
        self.assertEqual(metadata["size_bytes"], len(image_bytes))
        self.assertEqual(metadata["sha256"], hashlib.sha256(image_bytes).hexdigest())
        self.assertEqual(metadata["format"], "PNG")
        self.assertEqual(metadata["mime_type"], "image/png")
        self.assertEqual(metadata["extension"], ".png")
        self.assertEqual((metadata["width"], metadata["height"]), (3, 2))
        self.assertEqual(metadata["mode"], "RGB")
        self.assertEqual(metadata["exif"], {})
        self.assertIsNone(metadata["location"])
        self.assertIsNone(metadata["date_taken"])
        self.assertIsNone(metadata["camera"])
        self.assertIsNone(metadata["creator"])

    def test_extracts_exif_metadata(self):
        exif = Image.Exif()
        exif[270] = "Sample description"
        exif[ExifTags.Base.DateTimeOriginal] = "2024:06:15 10:30:00"
        exif[ExifTags.Base.Make] = "Acme"
        exif[ExifTags.Base.Model] = "Camera One"
        exif[ExifTags.Base.Artist] = "Alice"
        image_file = BytesIO()
        Image.new("RGB", (1, 1)).save(image_file, format="JPEG", exif=exif)

        response = self.client.post(
            "/metadata",
            files={"file": ("photo.jpg", image_file.getvalue(), "image/jpeg")},
        )

        self.assertEqual(response.status_code, 200)
        metadata = response.json()
        self.assertEqual(metadata["exif"]["ImageDescription"], "Sample description")
        self.assertEqual(metadata["date_taken"], "2024:06:15 10:30:00")
        self.assertEqual(metadata["camera"], "Acme Camera One")
        self.assertEqual(metadata["creator"], "Alice")

    def test_extracts_gps_location_from_exif(self):
        exif = Image.Exif()
        exif[ExifTags.IFD.GPSInfo] = {
            ExifTags.GPS.GPSLatitudeRef: "N",
            ExifTags.GPS.GPSLatitude: (
                IFDRational(37),
                IFDRational(48),
                IFDRational(30),
            ),
            ExifTags.GPS.GPSLongitudeRef: "W",
            ExifTags.GPS.GPSLongitude: (
                IFDRational(122),
                IFDRational(24),
                IFDRational(15),
            ),
            ExifTags.GPS.GPSAltitudeRef: 1,
            ExifTags.GPS.GPSAltitude: IFDRational(10),
        }
        image_file = BytesIO()
        Image.new("RGB", (1, 1)).save(image_file, format="JPEG", exif=exif)

        response = self.client.post(
            "/metadata",
            files={"file": ("photo.jpg", image_file.getvalue(), "image/jpeg")},
        )

        self.assertEqual(response.status_code, 200)
        location = response.json()["location"]
        self.assertAlmostEqual(location["latitude"], 37 + 48 / 60 + 30 / 3600)
        self.assertAlmostEqual(location["longitude"], -(122 + 24 / 60 + 15 / 3600))
        self.assertEqual(location["altitude_meters"], -10)

    def test_extracts_heic_metadata(self):
        image_file = BytesIO()
        Image.new("RGB", (3, 2), color="blue").save(image_file, format="HEIF")
        image_bytes = image_file.getvalue()

        response = self.client.post(
            "/metadata",
            files={"file": ("photo.heic", image_bytes, "image/heic")},
        )

        self.assertEqual(response.status_code, 200)
        metadata = response.json()
        self.assertEqual(metadata["format"], "HEIF")
        self.assertEqual(metadata["mime_type"], "image/heif")
        self.assertEqual(metadata["extension"], ".heif")
        self.assertEqual((metadata["width"], metadata["height"]), (3, 2))
        self.assertEqual(metadata["sha256"], hashlib.sha256(image_bytes).hexdigest())
        self.assertIsNone(metadata["owner"])

    def test_rejects_non_image_upload(self):
        response = self.client.post(
            "/metadata",
            files={"file": ("notes.txt", b"not an image", "text/plain")},
        )

        self.assertEqual(response.status_code, 415)
        self.assertEqual(
            response.json()["detail"],
            "Uploaded file is not a supported image",
        )


if __name__ == "__main__":
    unittest.main()
