import io
import math

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError


PASSPORT_WIDTH = 413
PASSPORT_HEIGHT = 531
PASSPORT_ASPECT = PASSPORT_WIDTH / PASSPORT_HEIGHT
PASSPORT_ASPECT_TOLERANCE = 0.01


class PassportPhotoError(ValueError):
    pass


def is_passport_aspect(width, height):
    if not width or not height:
        return False
    return abs((width / height) - PASSPORT_ASPECT) / PASSPORT_ASPECT <= PASSPORT_ASPECT_TOLERANCE


def passport_crop_params(post):
    values = [post.get(f'crop_{axis}') for axis in ('x', 'y', 'width', 'height')]
    if not any(values):
        return None

    try:
        crop = {
            'x': float(values[0]),
            'y': float(values[1]),
            'width': float(values[2]),
            'height': float(values[3]),
        }
    except (TypeError, ValueError):
        raise PassportPhotoError('Crop details are incomplete. Please crop the photo again.')

    if not all(math.isfinite(value) for value in crop.values()):
        raise PassportPhotoError('Crop details are invalid. Please crop the photo again.')

    tolerance = 0.001
    if (
        crop['x'] < -tolerance or crop['y'] < -tolerance or
        crop['width'] <= 0 or crop['height'] <= 0 or
        crop['x'] + crop['width'] > 1 + tolerance or
        crop['y'] + crop['height'] > 1 + tolerance
    ):
        raise PassportPhotoError('Crop area is invalid. Please crop the photo again.')

    crop['x'] = min(1.0, max(0.0, crop['x']))
    crop['y'] = min(1.0, max(0.0, crop['y']))
    crop['width'] = min(1.0 - crop['x'], max(0.0, crop['width']))
    crop['height'] = min(1.0 - crop['y'], max(0.0, crop['height']))

    if crop['width'] <= 0 or crop['height'] <= 0:
        raise PassportPhotoError('Crop area is invalid. Please crop the photo again.')

    return crop


def _crop_box(crop, image_size):
    image_width, image_height = image_size
    crop_width = crop['width'] * image_width
    crop_height = crop['height'] * image_height
    if crop_width <= 0 or crop_height <= 0:
        raise PassportPhotoError('Crop area is invalid. Please crop the photo again.')

    if crop_width / crop_height > PASSPORT_ASPECT:
        crop_width = crop_height * PASSPORT_ASPECT
    else:
        crop_height = crop_width / PASSPORT_ASPECT

    center_x = (crop['x'] + crop['width'] / 2) * image_width
    center_y = (crop['y'] + crop['height'] / 2) * image_height
    left = center_x - crop_width / 2
    top = center_y - crop_height / 2

    left = min(max(left, 0), image_width - crop_width)
    top = min(max(top, 0), image_height - crop_height)
    right = left + crop_width
    bottom = top + crop_height

    box = (
        max(0, min(image_width - 1, int(round(left)))),
        max(0, min(image_height - 1, int(round(top)))),
        max(1, min(image_width, int(round(right)))),
        max(1, min(image_height, int(round(bottom)))),
    )
    if box[2] <= box[0] or box[3] <= box[1]:
        raise PassportPhotoError('Crop area is too small. Please choose a larger area.')
    return box


def _flatten_transparency(image):
    if image.mode in ('RGBA', 'LA', 'PA'):
        rgba = image.convert('RGBA')
    elif image.mode == 'P':
        rgba = image.convert('RGBA')
        if rgba.getextrema()[3][0] == 255:
            return rgba.convert('RGB')
    else:
        return image.convert('RGB')

    background = Image.new('RGBA', rgba.size, (255, 255, 255, 255))
    return Image.alpha_composite(background, rgba).convert('RGB')


def prepare_passport_photo(uploaded_file, crop=None, filename='passport_photo.jpg'):
    try:
        with Image.open(uploaded_file) as opened_image:
            image = ImageOps.exif_transpose(opened_image).copy()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise PassportPhotoError('Uploaded file is not a valid image.') from exc

    image_width, image_height = image.size
    if crop is None:
        if not is_passport_aspect(image_width, image_height):
            raise PassportPhotoError(
                'This photo is not passport size (35mm x 45mm). '
                'Please crop it to passport size before uploading.'
            )
        box = (0, 0, image_width, image_height)
    else:
        box = _crop_box(crop, image.size)

    image = _flatten_transparency(image.crop(box))
    image = image.resize((PASSPORT_WIDTH, PASSPORT_HEIGHT), Image.Resampling.LANCZOS)

    output = io.BytesIO()
    image.save(output, 'JPEG', quality=92, optimize=True, progressive=True)
    output.seek(0)
    return ContentFile(output.getvalue(), name=filename)
