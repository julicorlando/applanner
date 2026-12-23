from django.test import SimpleTestCase
from django.urls import reverse

from .master import MASTER_RESOURCES
from .master_menu import AREAS, catalog


class MasterMenuTests(SimpleTestCase):
    def test_every_resource_appears_once_and_every_tool_resolves(self):
        areas = catalog(MASTER_RESOURCES, {})
        urls = [item["url"] for area in areas for item in area["items"]]
        self.assertEqual(len(urls), len(set(urls)), "uma página aparece em duas áreas")
        for slug in MASTER_RESOURCES:
            self.assertIn(reverse("master-resource-list", args=[slug]), urls, slug)
        tools = sum(len(area["tools"]) for area in AREAS)
        self.assertEqual(sum(1 for area in areas for item in area["items"] if item["tool"]), tools)

    def test_pages_that_had_no_link_are_now_in_the_menu(self):
        urls = {item["url"] for area in catalog(MASTER_RESOURCES, {}) for item in area["items"]}
        for name in ("master-ai", "master-charges", "master-reports", "master-retention", "master-alerts",
                     "master-help-questions"):
            self.assertIn(reverse(name), urls, name)
