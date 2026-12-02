"""
scrape_ust_dining_hall_menus.py

Scrapes weekly menus for the University of St. Thomas dining halls:
- The View: https://www.stthomas.edu/dining/locations/the-view/index.html
- Northsider: https://www.stthomas.edu/dining/locations/northsider/index.html
- Cornerstone Kitchen: https://www.stthomas.edu/dining/locations/cornerstone-kitchen/index.html

Each menu is saved into a separate JSON file inside the MENUS_FOLDER.
"""

import json
import os
import re
from datetime import datetime

import requests
import urllib3
from bs4 import BeautifulSoup, NavigableString, Tag

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Configuration Constants
# Specify weekday, "all", or None (defaults to today)
DAY_TO_FETCH = "all"
# Output directory for JSON files
MENUS_FOLDER = "src/data"

DINING_HALLS = [
    {
        "url": "https://www.stthomas.edu/dining/locations-menus-hours/the-view/menu/",
        "brunch_day": "saturday",
        "filename": "current-view-menu.json",
    },
    {
        "url": "https://www.stthomas.edu/dining/locations-menus-hours/northsider/menu/",
        "brunch_day": "sunday",
        "filename": "current-northsider-menu.json",
    },
    {
        "url": (
            "https://www.stthomas.edu/dining/locations-menus-hours/"
            "cornerstore-kitchen/menu/index.html"
        ),
        "brunch_day": None,
        "filename": "current-cornerstone-menu.json",
    },
]

WEEKDAYS = {
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
}

# Ensure output folder exists
os.makedirs(MENUS_FOLDER, exist_ok=True)

# Day Normalization
if not DAY_TO_FETCH or DAY_TO_FETCH.lower() == "today":
    DAY_TO_FETCH = datetime.now().strftime("%A")

DAY_TO_FETCH_LOWER = DAY_TO_FETCH.lower()


# Normalize whitespace and strip
def clean(text):
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()


# Text directly inside a tag, ignoring nested tags such as child unordered lists
def own_text(tag):
    return clean(
        "".join(str(node) for node in tag.children if isinstance(node, NavigableString))
    )


def extract_menu_items(ul_tag):
    """
    Recursively extract menu items from a <ul> structure.

    Returns:
        list: Items (str) and categories ({label: [items]}).
    """
    items = []
    for list_item in ul_tag.find_all("li", recursive=False):
        nested_ul = list_item.find("ul")
        if nested_ul:
            label = own_text(list_item) or "Items"
            items.append({label: extract_menu_items(nested_ul)})
        else:
            text = clean(list_item.get_text())
            if text:
                items.append(text)
    return items


def extract_cell_items(cell):
    """
    Extract items from a table cell.

    Handles plain <ul> cells, plus cells with a <p> heading before a <ul>
    (e.g. brunch's "<p><strong>Caruso's Breakfast</strong></p><ul>...</ul>").
    """
    items = []
    heading = None

    for child in cell.children:
        if not isinstance(child, Tag):
            continue
        if child.name == "ul":
            sub_items = extract_menu_items(child)
            if heading:
                items.append({heading: sub_items})
                heading = None
            else:
                items.extend(sub_items)
        elif child.name == "p":
            text = clean(child.get_text())
            if text:
                heading = text

    # A trailing heading with no list after it is just plain text
    if heading:
        items.append(heading)

    if not items:
        text = clean(cell.get_text())
        if text:
            items = [text]
    return items


def get_week_label(wrapper, heading_tag):
    sibling = heading_tag.find_next_sibling("div")
    if sibling:
        text = clean(sibling.get_text())
        if text:
            return text
    return "Unknown Week"


def station_names(table):
    header_row = table.find("thead")
    header_row = header_row.find("tr") if header_row else None
    if not header_row:
        return []
    return [clean(th.get_text()) for th in header_row.find_all("th")]


def scrape_menu(url, brunch_day, output_filename, request_timeout=10):
    """
    Scrape a dining menu from a given URL and save to JSON.

    Args:
        url (str): URL of the dining hall menu.
        brunch_day (str or None): "saturday" or "sunday" if brunch rule applies,
            otherwise None.
        output_filename (str): Name of the JSON file to write results to.
        request_timeout (int, optional): Timeout for HTTP requests in seconds.

    Returns:
        dict: Parsed menu data organized by week, meal, day, and station.
    """
    response = requests.get(url, timeout=request_timeout, verify=False)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    menu_data = {}
    special_day_only = bool(brunch_day) and DAY_TO_FETCH_LOWER == brunch_day

    for wrapper in soup.find_all("div", class_="Table__Wrapper"):
        heading_tag = wrapper.find("h2")
        table = wrapper.find("table")
        if not heading_tag or not table:
            continue

        heading = clean(heading_tag.get_text())  # e.g. "Saturday Brunch Menu"
        week_label = get_week_label(wrapper, heading_tag)
        is_brunch = "brunch" in heading.lower()

        if is_brunch:
            meal_name = "Brunch"
        else:
            meal_name = re.sub(r"\s*menu\s*$", "", heading, flags=re.I) or heading

        if special_day_only and meal_name not in ("Brunch", "Dinner"):
            continue

        table_body = table.find("tbody")
        if not table_body:
            continue

        columns = station_names(table)
        has_day_column = bool(columns) and columns[0].lower() == "day of week"

        for row in table_body.find_all("tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            if not cells:
                continue

            if has_day_column:
                # First cell is the day; the rest are stations
                day_name = clean(cells[0].get_text())
                station_cells = cells[1:]
            else:
                # Brunch-style table: one row, no day column
                first_word = heading.split()[0] if heading else ""
                if first_word.lower() in WEEKDAYS:
                    day_name = first_word.capitalize()
                elif brunch_day:
                    day_name = brunch_day.capitalize()
                else:
                    day_name = "Brunch"
                station_cells = cells

            if DAY_TO_FETCH_LOWER != "all" and day_name.lower() != DAY_TO_FETCH_LOWER:
                continue

            day_dict = (
                menu_data.setdefault(week_label, {})
                .setdefault(meal_name, {})
                .setdefault(day_name, {})
            )

            for cell in station_cells:
                station_name = clean(cell.get("data-label", "")) or "Unknown Station"
                day_dict[station_name] = extract_cell_items(cell)

    # Ensure brunch comes before dinner on sites that have both
    for week_label, meal_dict in menu_data.items():
        if "Brunch" in meal_dict and "Dinner" in meal_dict:
            reordered = {}
            for meal, value in meal_dict.items():
                if meal == "Dinner":
                    continue
                reordered[meal] = value
                if meal == "Brunch":
                    reordered["Dinner"] = meal_dict["Dinner"]
            if "Dinner" not in reordered:
                reordered["Dinner"] = meal_dict["Dinner"]
            menu_data[week_label] = reordered

    output_path = os.path.join(MENUS_FOLDER, output_filename)
    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(menu_data, file, indent=4, ensure_ascii=False)

    return menu_data


def main():
    """Run scrapers for all dining halls and save to JSON."""
    for hall in DINING_HALLS:
        print(f"Scraping {hall['url']} → {hall['filename']}")
        scrape_menu(hall["url"], hall["brunch_day"], hall["filename"])
    print(f"All menus scraped into '{MENUS_FOLDER}/'.")


if __name__ == "__main__":
    main()
