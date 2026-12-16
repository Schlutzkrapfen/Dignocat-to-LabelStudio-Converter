import json
import os
import asyncio
import logging

from pathlib import Path

import numpy as np
from PIL import Image, ImageChops
from check_options import check_if_hole, test_if_brush, test_if_fill
from controll import find_duplicates_of
from get_info import get_thooth_id, get_tooth_descriptions
from screenshots import get_anatomie, get_refrence_image, get_theeh_picture, get_user_screenshoots
from task_item import BrushValue,  InnerAnnotation,  Prediction, TaskItem, Value
import shutil
from label_studio_converter import brush

from helper_functions import get_info, make_path, strip_keys, to_percent,get_image_size,to_confidence
from typing import cast
from label_converter import  map_label
logger = logging.getLogger(__name__)

ERROR_PROZENTAGE = 50


async def get_difference(refrence_path:Path, image_path:Path)-> str:
    """
        Compute the pixel-wise difference between a reference image and a
        comparison image, and save the result as a PNG file.

        Opens both images, converts them to RGB, and computes the absolute
        per-pixel difference between them using `ImageChops.difference`. The
        resulting difference image is saved to a fixed output directory
        (`../output/diff.png`, relative to this file's location) and the
        saved file path is returned.

        Args:
            refrence_path (str): Path to the reference (baseline) image.
            image_path (str): Path to the image to compare against the
                reference image.

        Returns:
            str: Absolute path to the saved difference image (`diff.png`).

        Raises:
            FileNotFoundError: If either `refrence_path` or `image_path`
                does not point to an existing file.
            OSError: If either file cannot be opened/identified as an image
                by Pillow.

        Warning:
            - The two images must have the same dimensions. Size mismatches
              are NOT currently handled.
              """

    try:
        img1 = Image.open(refrence_path).convert("RGB")
        img2 = Image.open(image_path).convert("RGB")
    except FileNotFoundError:
        raise FileNotFoundError(f"either `refrence_path`:{refrence_path} or `image_path`:{image_path} does not point to an existing file.")
    except OSError:
        raise OSError(f"either `refrence_path`:{refrence_path} or `image_path':{image_path} cannot be opened/identified as an image by Pillow.")

   # if img1.size != img2.size:
   #     img2 = img2.resize(img1.size, Image.Resampling.LANCZOS)
    diff = ImageChops.difference(img1, img2)
    base_dir = os.path.dirname(await asyncio.to_thread(os.path.abspath,__file__))
    output_dir = os.path.join(base_dir, "../output")
    save_path = os.path.join(output_dir, "diff.png")

    diff.save(save_path)
    return save_path


async def get_json_cordinates(difference_image:str)->tuple[float,float,float,float]:
    """Converts pixel bounding box coordinates into Label Studio percentage values.

        Args:
            difference_image: Path to the image file to analyze.

        Returns:
            tuple[float, float, float, float]: Normalized coordinates as percentages:
                (x_percentage, y_percentage, width_percentage, height_percentage).

        Raises:
            ValueError: If the calculated width exceeds `Error_prozentage`.
        """
    img_width, img_height = get_image_size(difference_image)
    x_pixels, y_pixels, x2pixel, y2pixel = get_coordinates(difference_image)
    width_pixels = -x_pixels + x2pixel
    height_pixels = -y_pixels + y2pixel
    x_pct = to_percent(x_pixels, img_width)
    y_pct = to_percent(y_pixels, img_height)
    w_pct = to_percent(width_pixels, img_width)
    h_pct = to_percent(height_pixels, img_height)
    if w_pct > ERROR_PROZENTAGE:
        raise ValueError(
            "Something went wrong with getting a Thooth label is over 50 %"
        )
    return x_pct, y_pct, w_pct, h_pct



def get_coordinates(difference_path:str)-> tuple[float,float,float,float]:
    """
       Compute the bounding box of the non-black region in a difference image.

       Loads the image, converts it to grayscale, and finds the pixels
       brighter than a fixed threshold (i.e. pixels that differ from
       black). Returns the bounding box enclosing those pixels.

       Args:
           difference_path (str): Path to the difference image to analyze.

       Returns:
           tuple[float, float, float, float]: Bounding box as
               (x_min, y_min, x_max, y_max). Returns (0, 0, 0, 0) if no
               difference is found.
       """
    img = Image.open(difference_path).convert("L")  # grayscale
    arr = np.array(img)
    non_black = arr > 10
    coords = np.argwhere(non_black)  # Returns [row, col] pairs

    if len(coords) == 0:
        return 0, 0, 0, 0
    else:
        top_left = cast(list[float] ,coords.min(axis=0))  # smallest row, smallest col
        bottom_right = cast(list[float],coords.max(axis=0))  # largest row, largest col

        return top_left[1], top_left[0], bottom_right[1], bottom_right[0]




def outer_json(user_id: int, image_path: Path, id: str, inner_json: list[InnerAnnotation])->TaskItem:

    """Makes the outer JSON file that is needed once per person/X-ray.

        Args:
            user_id: ID for the User/X-ray.
            id: The ID for the prediction in str format.
            inner_json: All the predictions without ID and Model_version name.

        Returns:
            TaskItem: An item formatted for Label Studio.+Option settings
        """
    predictions:Prediction = {"id": id, "result": inner_json, "model_version": "Diagnocat"}

    task:TaskItem = {
            "id": user_id,
            "data": {
                "image": f"/data/local-files/?d=/Dignocat-to-LabelStudio-Converter/{image_path}"
            },
            "predictions": [predictions],
        }

    return task


def inner_json(
    label: str,
    x: float,
    y: float,
    w: float,
    h: float,
    sub_index:int,
    prozent:str,
    label_catorgie:str,
    option:str,thoot_id:str,
    rle:list | None,
)->InnerAnnotation:
    """Creates an individual annotation object for a labeled region.

        Builds a brush (RLE mask) annotation if `rle` is given, otherwise a
        rectangle annotation.

        Args:
            label: The specific label text (e.g., "Füllung").
            x: The horizontal starting coordinate of the bounding box.
            y: The vertical starting coordinate of the bounding box.
            w: The width of the bounding box.
            h: The height of the bounding box.
            sub_index: A unique index used to generate the annotation ID.
            prozent: The prediction confidence as a percentage string (e.g., "96%").
            label_catorgie: The category identifier, used as the annotation's `from_name`.
            option: Additional option value to store with the annotation.
            thoot_id: Identifier required for the option.
            rle: Run-length-encoded mask. If not None, a brush annotation is
                created and the box coordinates are ignored.

        Returns:
            InnerAnnotation: A dictionary representing a single formatted annotation
                ready for Label Studio.
        """
    task:InnerAnnotation
    type:str = ""
    if rle is not None :
        values:Value | BrushValue = {
           "brushlabels" : [label],
           "format": "rle",
           "rle": rle
        }
        type = "brushlabels"

    else:
        values: Value | BrushValue = {
            "rotation": 0,
            "rectanglelabels": [label],
            "x": x,
            "y": y,
            "width": w,
            "height": h,
        }
        type = "rectanglelabels"

    task =  (
        {
            "from_name":  str(label_catorgie),
            "to_name": "image",
            "type": type,
            "id": "ann" + str(sub_index),
            "value": values,
            "score": to_confidence(prozent),
            "options":option,
            "thoot_id": thoot_id
        }
    )
    return task


def dump_json(task: list[TaskItem],output_path:Path=Path("output.json")):
    """Save the task list to a JSON file, excluding internal-only fields.

    Removes the "combine" and "thoot_id" keys (used only internally)
    before writing the output, since TypedDict has no built-in way to
    exclude fields at serialization time.

    Args:
        task: The list of TaskItem objects to save.
        output_path: The path to save the JSON file to.
    """
    cleaned = strip_keys(task, { "thoot_id","options"})
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w") as f:
        json.dump(cleaned, f, indent=2)
    print(f"saved json to {output_path}")

async def get_task(label_Data:dict[str, list[dict[str, str]]],user_id:int,info:dict,tries_until_new_refrence_picture:int = 10,delete_refrence_image:bool = False)->TaskItem :
    """Builds a labeling task from per-tooth screenshots vs a reference image.

       For each tooth description, maps its type to labels, resolves its
       tooth id, captures its screenshot, and diffs it against the reference
       image to derive bounding box coordinates. Failing entries are skipped
       with a warning.

       Retries recursively if the reference image can't be resolved, or if
       coordinate extraction fails repeatedly (up to
       `tries_until_new_refrence_picture` times) — the latter regenerates the
       reference image after deleting existing screenshot folders.

       Args:
           label_Data: Mapping used by `map_label` to resolve a label's
               categories and options.
           user_id: User identifier, used to build image file paths.
           tries_until_new_refrence_picture: Failures allowed before
               regenerating the reference image. Defaults to 10.
           delete_refrence_image: If True, forces reference image
               regeneration and checks for duplicates in "output".
               Defaults to False.

       Returns:
           TaskItem: The generated task.

       Raises:
           ValueError: If `delete_refrence_image` is True and duplicate
               reference images are found in "output".
       """
    not_conv_labels = await get_tooth_descriptions()

    inner_task:list[ InnerAnnotation] = []
    id_addition:int = 0

    try:
        refrence_image_path:Path = await get_refrence_image(make_path(user_id, info), not delete_refrence_image)
    except LookupError as e:
        print(f"Fatal Error:{e}, tries again")
        return await get_task(label_Data,user_id,info)
    if delete_refrence_image:
        refrence_image_amount = len(find_duplicates_of(refrence_image_path, Path("output")))
        print(f"found {refrence_image_amount} duplictes")
        if refrence_image_amount > 0:
            print(f"Warning: found duplicates of {refrence_image_path}")
            await asyncio.to_thread(refrence_image_path.unlink, missing_ok=True)
            raise ValueError(f"found duplicates of {refrence_image_path}")

    for i, non_conv_label in enumerate(not_conv_labels):
        labels:list[str]
        label_categories:list[str]
        try:
            labels, label_categories,options = map_label(
            non_conv_label["type"], label_Data
        )
        except ValueError as e:
            print(f"Info: {e}")
            continue
        try:

            thooth_id = await get_thooth_id( int(non_conv_label["id"]))

            paths = await get_theeh_picture( thooth_id, user_id)
        except ValueError as e :
            print(f"Warning: {e}")
            continue

        print(f"Saved {paths}")

        try:
            difference_path = await get_difference(refrence_image_path, paths)

        except (FileNotFoundError,OSError)as e:
            print(e)
            continue
        try:

            x, y, w, h = await get_json_cordinates(difference_path)
        except ValueError as e:
            tries_until_new_refrence_picture -= 1
            if tries_until_new_refrence_picture == 0:
                print("Refrence Image is wrong let's try again")
                print(f"deleted {delete_screenshots_with_id(str(user_id))} old imaged")
                return await get_task(label_Data, user_id,info,delete_refrence_image=True)
            print(f"Something went wrong with label {non_conv_label}: {e}")
            continue

        for k, _ in enumerate(labels):
            rle = None
            if test_if_brush(options[k]):
                mask_img = Image.open(difference_path).convert("L")
                mask = ((np.array(mask_img) > 20) * 255).astype(np.uint8)

                # match the image size (2400 x 1920)
                IMG_W, IMG_H = 2400, 1920
                if mask.shape != (IMG_H, IMG_W):
                    mask = mask[:IMG_H, :IMG_W]          # if it was padded
                    # mask = cv2.resize(mask, (IMG_W, IMG_H), interpolation=cv2.INTER_NEAREST)  # if it was scaled
                rle = brush.mask2rle(mask)
            inner_task.append( inner_json(
                labels[k], x, y, w, h, i +id_addition , "100%", label_categories[k],options[k],thooth_id, rle
            ))
            id_addition +=1
        if refrence_image_path == Path("."):
            print("Refrence Image is none")
            continue
    try:
        images_paths = await get_user_screenshoots( user_id)
    except (ValueError,RecursionError):
        raise ValueError(f"something wrong with the {refrence_image_path} ")

    images_paths.extend(await get_anatomie(user_id))


    return( await make_json(
                    images_paths, label_Data, refrence_image_path, inner_task,len(not_conv_labels)+id_addition
            ))



async def make_json(images_paths:list[Path], label_Data: dict[str, list[dict[str, str]]], refrence_image_path:Path, task :list[InnerAnnotation] , current_id:int,)->TaskItem:
        """Diff each image against a reference image and append the resulting annotations to `task`.
            Args:
                images_paths: Paths to the tooth images to process.
                label_Data: Lookup table used to resolve a label key to a (label, category) pair.
                refrence_image_path: Path to the reference image each entry is diffed against.
                task: List of annotations to append to (mutated in place).
                current_id:id that should be added.

            Returns:
                TaskItem: `task` wrapped with the user_id/id of the last processed image.

            Raises:
                ValueError: If a resolved label has no category.
            """
        id = 0
        user_id = 0
        options = []
        thooth_leng = len(str(refrence_image_path))
        for paths in images_paths:
            patient_id,picture_id,diagnocat_label,prozent,sub_id = get_info(str(paths))
            try:
                label, label_categorie,options = map_label(diagnocat_label, label_Data)
            except ValueError as e:
                print(f"Info: {e}")
                continue


            user_id = patient_id
            id = picture_id + thooth_leng
            rle = None
            try:
                difference_path = await get_difference(refrence_image_path, paths)
            except (ValueError,FileNotFoundError,OSError) as e :
                print(f"Error: {e}")
                continue
            hole:bool = False
            for i,_ in enumerate(label):
                if check_if_hole(options[i]):
                    hole = True
                if test_if_brush(options[i]):
                    mask_img = Image.open(difference_path).convert("L")
                    mask = ((np.array(mask_img) > 20) * 255).astype(np.uint8)
                    if test_if_fill(options[i]):      # your fill option
                        mask = fill_mask(mask)

                    rle = brush.mask2rle(mask)
            try:
                if rle is None:
                    x, y, w, h = await get_json_cordinates(difference_path)
                else:
                    w = 1
                    h = 1
                    x = 0
                    y = 0
            except (ValueError,FileNotFoundError,OSError) as e :
                print(f"Error: {e}")
                continue
            if w == 0 and h == 0 or hole:
                if not hole:
                    logger.warning(
                        f"Something went wrong with id= {id},user_id={user_id},label={label}/{diagnocat_label},thoot_id = {sub_id}\n removed the broken Picture. "
                    )
                os.remove(paths)
                paths = await get_theeh_picture(sub_id, id)
                difference_path = await  get_difference(refrence_image_path, paths)
                if rle is None:
                    try:
                        x, y, w, h = await get_json_cordinates(difference_path)
                    except ValueError:
                        continue
                    if w == 0 and h == 0:
                        logger.error("Failed to get the  hole thoot Picture as replacement")
                        continue

            if label_categorie is None:
                raise ValueError("label Category doesen't exist")
            for i,_ in enumerate(label):
                task.append(inner_json(label[i], x, y, w, h, id+current_id, prozent, label_categorie[i],options[i],sub_id, rle))
                id +=1
        return outer_json(user_id, refrence_image_path,str(id), task)

def delete_screenshots_with_id(id:str,teeth_folder:Path =Path("output/teeth-screenshoots"),screenshot_folder:Path=Path("output/screenshoots"))->int:
    """Delete files whose names start with ``id`` in both screenshot folders.

        Args:
            id: Filename prefix to match (prefix match; empty string matches all).
            teeth_folder: Folder of teeth screenshots.
            screenshot_folder: Folder of general screenshots.

        Returns:
            Number of files deleted.
        """
    deleted = 0
    for folder in (teeth_folder, screenshot_folder):
        for file in folder.glob(f"{id}*"):
            if file.is_file():
                file.unlink()
                deleted += 1
    return deleted


def delete_screenshot_folders(teeth_folder:Path =Path("output/teeth-screenshoots"),screenshot_folder:Path=Path("output/screenshoots") ):
    """Deletes the folders containing previously generated screenshots.

        Removes the teeth-screenshot folder and the general screenshot
        folder (along with all their contents) if they exist, to save disk space.

        Args:
            teeth_folder (Path): Path to the folder containing teeth
                screenshots. Defaults to Path("output/teeth-screenshoots").
            screenshot_folder (Path): Path to the folder containing general
                screenshots. Defaults to Path("output/screenshots").
    """
    if teeth_folder.exists():
        shutil.rmtree(teeth_folder)
    if screenshot_folder.exists():
        shutil.rmtree(screenshot_folder)
    print("Deleted the old screenshots of the single labels")


def fill_mask(mask: np.ndarray) -> np.ndarray:
    """Return a mask with the bounding box of all painted pixels filled with 255.

       Args:
           mask: 2D array where non-zero values are painted pixels.

       Returns:
           Array of the same shape and dtype. If nothing is painted,
           ``mask`` is returned as is.
       """
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return mask
    filled = np.zeros_like(mask)
    filled[ys.min():ys.max() + 1, xs.min():xs.max() + 1] = 255
    return filled
