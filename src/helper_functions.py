import os
from pathlib import Path
from PIL import Image
from typing import TypeGuard

from task_item import BrushValue, InnerAnnotation, TaskItem, Value
def is_rect(value:Value|BrushValue)->TypeGuard[Value]:
    """Checks if the value is a rectangle.
    Args:
        value (Value | BrushValue): The value to check.
    Returns:
        bool: True if the value is a rectangle, False otherwise.

    """
    return "rectanglelabels" in value
def is_brush(value:Value|BrushValue)->TypeGuard[BrushValue]:
    """Checks if the value is a BrushValue.
    Args:
        value (Value | BrushValue): The value to check.
    Returns:
        bool: True if the value is a BrushValue, False otherwise.
    """
    return "brushlabels" in value


def find_heighest_height(annotations: list[InnerAnnotation]) -> float:
    """Finds the heighest height in the annotations.

    Args:
        annotations (list[InnerAnnotation]): List of annotations to search.

    Returns:
        float: The heighest height found in the annotations.
    """
    info_brush = False
    max_height = 0
    for annotation in annotations:
        if not is_rect(annotation["value"]):
            info_brush = True
            continue
        max_height = max(max_height, annotation["value"]["height"])
    if info_brush:
        print("Info: brush isn't included in the height calculation")
    return max_height

def get_info(filename: str)-> tuple[int,int,str,str,str]:
    """Gets the info out of the filename.

        Args:
            filename (str): Path to the image, expected format:
                "Path/to/PatientId_PictureId_What-it-is_Prozent_SubId.png".

        Returns:
            tuple[int, str, str, str, str]: A tuple containing, in order,
            the patient ID (int), picture ID, "what-it-is" label, percent
            value, and sub ID/Thooth id (all str), parsed from the filename.
        """

    filename = os.path.basename(filename)  # removes "output/"
    name, _ext = os.path.splitext(filename)
    parts:list[str] = name.split("_")
    return int(parts[0]), int(parts[1]) , parts[2], parts[3], parts[4]

def get_path_from_taskItem(item:TaskItem)-> Path:
    """Extracts the relative image path from a task item.

        Takes the full image path stored in the task item and keeps only
        the last two path components (e.g. "folder/image.png").

        Args:
            item (TaskItem): Task item containing the image path under
                `item["data"]["image"]`.

        Returns:
            Path: The relative path consisting of the last two components
            of the original image path.
    """
    path = item["data"]["image"]
    parts = path.split("/")
    result = "/".join(parts[-2:])
    return Path(result)

def get_image_size(imagePath: str)->tuple[int,int]:
    """Gets the image size of a path.

        Args:
            imagePath: Path to the image.

        Returns:
            tuple[int, int]: Image size in (width, height) format.
        """
    img = Image.open(imagePath)
    return img.size


def to_percent(value: float, dimension: float) -> float:
    """Normalizes a coordinate or size value to a percentage of an image dimension.

        Args:
            value: The coordinate or size in pixels (e.g., bounding box width or X coordinate).
            dimension: The corresponding image dimension in pixels (width or height).

        Returns:
            float: The value expressed as a percentage of the dimension (between 0.0 and 100.0).
        """
    return (value / dimension) * 100

def get_user_id_from_TaskItem(task: TaskItem) -> int:
    """Extracts the user ID from the task item.

    Args:
        task: The task item from which to extract the user ID.

    Returns:
       int : The user ID associated with the task.
    """
    return task["id"]

def get_path_from_TaskItem(task: TaskItem) -> Path:
    """Extracts the path from the task item.

    Args:
        task: The task item from which to extract the path.

    Returns:
        Path: The path associated with the task.
    """
    p = Path(task["data"]["image"])
    result = Path(*p.parts[-2:])
    return result


def to_confidence(value: str)->float:
    """Converts a percentage string to a float value (e.g., "50%" -> 0.5).

        Args:
            value: The percentage string to convert (e.g., "96%").

        Returns:
            float: A value between 0.0 and 1.0, or 0.0 if the conversion fails.
    """

    if "%" not in value:
        print(f"Warning: '{value}' is not a percentage!")
        return 0.0
    cleaned: str = value.strip("%").strip()
    try:
        return float(cleaned) / 100
    except ValueError:
        print(f"Warning: '{value}' could not be converted!")
        return 0.0

def strip_keys(obj, keys_to_remove: set[str]):
    """Recursively remove the given keys from nested dicts and lists.

    Args:
        obj: The object to clean (dict, list, or any other value).
        keys_to_remove: Set of key names to strip out at any nesting level.

    Returns:
        A new object with the same structure as `obj`, but without the
        specified keys.
    """
    if isinstance(obj, dict):
        return {
            k: strip_keys(v, keys_to_remove)
            for k, v in obj.items()
            if k not in keys_to_remove
        }
    elif isinstance(obj, list):
        return [strip_keys(item, keys_to_remove) for item in obj]
    else:
        return obj

def make_path(user_id: int, info: dict[str, str]) -> Path:
    """Build the output PNG path for a user from their info.

        The filename is the parts joined by ``_`` in this order:
        ``user_id``, ``name``, ``sex``, then ``age`` and ``id`` if present.

        Args:
            user_id: Numeric user ID, used as the first part of the filename.
            info: Patient info. Required keys: ``"name"``, ``"sex"``.
                Optional keys:

                - ``"age"``: String like ``"12 Jahre"``. Only the number is
                  used; if the unit is ``"Monate"``, the age becomes ``"0"``.
                - ``"id"``: Extra ID appended to the filename.

        Returns:
            Path of the form ``output/<user_id>_<name>_<sex>[_<age>][_<id>].png``.

        """
    parts = [str(user_id), info["name"], info["sex"]]

    if "age" in info:
        value, _, unit = info["age"].partition(" ")
        parts.append("0" if unit == "Monate" else str(int(value)))

    if "id" in info:
        parts.append(info["id"])

    return Path("output") / ("_".join(parts) + ".png")
