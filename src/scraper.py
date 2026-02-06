"""
Twitter Bookmarks Scraper using Playwright browser automation.
Supports bookmark folders and handles pagination.
"""

import os
import sys
import json
import time
import re
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, asdict
from playwright.sync_api import sync_playwright, Page, Browser

@dataclass
class Tweet:
    """Represents a scraped tweet."""
    tweet_id: str
    author_username: str
    author_display_name: str
    content: str
    timestamp: Optional[str]
    folder: str
    url: str
    media_urls: list
    scraped_at: str

    def to_dict(self):
        return asdict(self)


class TwitterBookmarksScraper:
    """Scrapes Twitter bookmarks including folder organization."""

    def __init__(self, browser_data_dir: Optional[str] = None, headless: bool = False):
        self.browser_data_dir = browser_data_dir or "./browser_data"
        self.headless = headless
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None

    def _setup_browser(self, playwright):
        """Initialize browser with persistent context for session reuse."""
        os.makedirs(self.browser_data_dir, exist_ok=True)

        headless = self.headless
        if not headless and sys.platform == "linux" and not os.environ.get("DISPLAY"):
            print("No DISPLAY found — forcing headless mode")
            headless = True

        try:
            self.browser = playwright.chromium.launch_persistent_context(
                self.browser_data_dir,
                channel="chrome",
                headless=headless,
                viewport={"width": 1280, "height": 900},
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/143.0.0.0 Safari/537.36",
                args=[
                    "--disable-blink-features=AutomationControlled",
                ],
            )
        except Exception as e:
            if "chrome" in str(e).lower() or "executable" in str(e).lower():
                raise RuntimeError(
                    "Error: Google Chrome is not installed. "
                    "Please install it from https://google.com/chrome"
                ) from e
            raise
        self.page = self.browser.pages[0] if self.browser.pages else self.browser.new_page()

    def _needs_login(self) -> bool:
        """Check if the current page is showing a login prompt.
        Waits for either tweet content or a login form to appear."""
        try:
            # Wait for either a tweet or the login form to appear
            self.page.wait_for_selector(
                '[data-testid="tweet"], input[autocomplete="username"]',
                timeout=15000
            )
        except Exception:
            pass
        login_input = self.page.query_selector('input[autocomplete="username"]')
        return login_input is not None

    def login(self, username: str, password: str) -> bool:
        """
        Log into X/Twitter. Only needed if session has expired.
        Returns True if login successful or already logged in.
        """
        self.page.goto("https://x.com/login", wait_until="domcontentloaded")
        time.sleep(3)

        # Check if already logged in
        if not self._needs_login():
            print("Already logged in!")
            return True

        try:
            # Enter username
            username_input = self.page.wait_for_selector('input[autocomplete="username"]', timeout=10000)
            username_input.click()
            time.sleep(0.5)
            username_input.fill(username)
            time.sleep(1)
            self.page.click('text="Next"')
            time.sleep(3)

            # Handle potential username verification
            try:
                verify_input = self.page.wait_for_selector('input[data-testid="ocfEnterTextTextInput"]', timeout=3000)
                verify_input.click()
                time.sleep(0.5)
                verify_input.fill(username)
                time.sleep(1)
                self.page.click('text="Next"')
                time.sleep(3)
            except Exception:
                pass

            # Enter password
            password_input = self.page.wait_for_selector('input[type="password"]', timeout=10000)
            password_input.click()
            time.sleep(0.5)
            password_input.fill(password)
            time.sleep(1)
            self.page.click('text="Log in"')
            time.sleep(5)

            # Verify login success — check that login form is gone
            if not self._needs_login():
                print("Login successful!")
                return True
            else:
                print(f"Login may have failed. Current URL: {self.page.url}")
                return False

        except Exception as e:
            print(f"Login error: {e}")
            return False

    def get_bookmark_folders(self) -> list[dict]:
        """Get list of bookmark folders."""
        folders = [{"id": "all", "name": "All Bookmarks"}]

        self.page.goto("https://x.com/i/bookmarks", wait_until="domcontentloaded")
        time.sleep(3)

        try:
            # Look for folder links on the bookmarks page
            folder_elements = self.page.query_selector_all('a[href*="/i/bookmarks/"]')

            for elem in folder_elements:
                href = elem.get_attribute("href")
                name = elem.inner_text().strip()
                if href and name:
                    folder_id = href.split("/")[-1]
                    if folder_id and folder_id != "all":
                        folders.append({"id": folder_id, "name": name})

        except Exception as e:
            print(f"Error getting folders: {e}")

        return folders

    def _extract_tweet_id(self, url: str) -> Optional[str]:
        """Extract tweet ID from URL."""
        match = re.search(r'/status/(\d+)', url)
        return match.group(1) if match else None

    def _parse_tweet_element(self, tweet_elem, folder_name: str) -> Optional[Tweet]:
        """Parse a tweet element into a Tweet object."""
        try:
            # Get tweet link to extract ID
            link_elem = tweet_elem.query_selector('a[href*="/status/"]')
            if not link_elem:
                return None

            tweet_url = "https://x.com" + link_elem.get_attribute("href")
            tweet_id = self._extract_tweet_id(tweet_url)
            if not tweet_id:
                return None

            # Get author info
            author_elem = tweet_elem.query_selector('[data-testid="User-Name"]')
            if author_elem:
                author_text = author_elem.inner_text()
                lines = author_text.split('\n')
                author_display_name = lines[0] if lines else "Unknown"
                author_username = lines[1].replace("@", "") if len(lines) > 1 else "unknown"
            else:
                author_display_name = "Unknown"
                author_username = "unknown"

            # Get tweet content
            content_elem = tweet_elem.query_selector('[data-testid="tweetText"]')
            content = content_elem.inner_text() if content_elem else ""

            # Get timestamp
            time_elem = tweet_elem.query_selector('time')
            timestamp = time_elem.get_attribute("datetime") if time_elem else None

            # Get media URLs
            media_urls = []
            img_elems = tweet_elem.query_selector_all('[data-testid="tweetPhoto"] img')
            for img in img_elems:
                src = img.get_attribute("src")
                if src and "twimg.com" in src:
                    media_urls.append(src)

            video_elems = tweet_elem.query_selector_all('video')
            for video in video_elems:
                src = video.get_attribute("src")
                if src:
                    media_urls.append(src)

            return Tweet(
                tweet_id=tweet_id,
                author_username=author_username,
                author_display_name=author_display_name,
                content=content,
                timestamp=timestamp,
                folder=folder_name,
                url=tweet_url,
                media_urls=media_urls,
                scraped_at=datetime.utcnow().isoformat()
            )

        except Exception as e:
            print(f"Error parsing tweet: {e}")
            return None

    def scrape_bookmarks(self, folder_id: str = "all", folder_name: str = "All Bookmarks",
                         max_tweets: int = 500, existing_ids: set = None) -> list[Tweet]:
        """
        Scrape bookmarks from a specific folder.
        Stops when encountering existing tweets or reaching max_tweets.
        """
        existing_ids = existing_ids or set()
        tweets = []
        seen_ids = set()

        # Navigate to folder
        if folder_id == "all":
            url = "https://x.com/i/bookmarks"
        else:
            url = f"https://x.com/i/bookmarks/{folder_id}"

        self.page.goto(url, wait_until="domcontentloaded")
        time.sleep(3)

        consecutive_existing = 0
        scroll_attempts = 0
        max_scroll_attempts = 50

        while len(tweets) < max_tweets and scroll_attempts < max_scroll_attempts:
            # Find all tweet elements
            tweet_elements = self.page.query_selector_all('[data-testid="tweet"]')

            new_tweets_found = False
            for elem in tweet_elements:
                tweet = self._parse_tweet_element(elem, folder_name)
                if tweet and tweet.tweet_id not in seen_ids:
                    seen_ids.add(tweet.tweet_id)

                    if tweet.tweet_id in existing_ids:
                        consecutive_existing += 1
                        if consecutive_existing >= 5:
                            print(f"Found {consecutive_existing} existing tweets in a row, stopping.")
                            return tweets
                    else:
                        consecutive_existing = 0
                        tweets.append(tweet)
                        new_tweets_found = True
                        print(f"Scraped tweet {len(tweets)}: {tweet.tweet_id}")

            # Scroll down
            self.page.evaluate("window.scrollBy(0, 800)")
            time.sleep(1.5)
            scroll_attempts += 1

            # Check if we've reached the end
            if not new_tweets_found:
                time.sleep(2)
                new_elements = self.page.query_selector_all('[data-testid="tweet"]')
                if len(new_elements) == len(tweet_elements):
                    print("No new tweets loaded, reached end of bookmarks.")
                    break

        return tweets

    def scrape_all_folders(self, existing_ids: set = None, max_per_folder: int = 500) -> list[Tweet]:
        """Scrape all bookmark folders."""
        all_tweets = []
        existing_ids = existing_ids or set()

        folders = self.get_bookmark_folders()
        print(f"Found {len(folders)} folders: {[f['name'] for f in folders]}")

        for folder in folders:
            print(f"\nScraping folder: {folder['name']}")
            folder_tweets = self.scrape_bookmarks(
                folder_id=folder["id"],
                folder_name=folder["name"],
                max_tweets=max_per_folder,
                existing_ids=existing_ids
            )
            all_tweets.extend(folder_tweets)
            print(f"Got {len(folder_tweets)} tweets from {folder['name']}")

            # Update existing_ids to avoid duplicates across folders
            for tweet in folder_tweets:
                existing_ids.add(tweet.tweet_id)

        return all_tweets

    def run(self, username: str = None, password: str = None,
            existing_ids: set = None) -> list[Tweet]:
        """Main entry point for scraping.

        If headless=False, opens a visible browser only for login, then
        closes it and reopens headless for the actual scraping.
        """
        with sync_playwright() as playwright:
            # First pass: check if login is needed
            self._setup_browser(playwright)
            try:
                self.page.goto("https://x.com/i/bookmarks", wait_until="domcontentloaded")
                time.sleep(3)
                needs_login = self._needs_login()
            finally:
                self.browser.close()

            if needs_login:
                if not username or not password:
                    raise ValueError("Not logged in and no credentials provided")
                # Open visible browser for login
                saved_headless = self.headless
                self.headless = False
                self._setup_browser(playwright)
                try:
                    self.page.goto("https://x.com/login", wait_until="domcontentloaded")
                    time.sleep(3)
                    if not self.login(username, password):
                        raise RuntimeError("Login failed")
                finally:
                    self.browser.close()
                    self.headless = saved_headless

            # Scrape headless (session cookies are persisted on disk)
            saved_headless = self.headless
            self.headless = True
            self._setup_browser(playwright)
            try:
                tweets = self.scrape_all_folders(existing_ids=existing_ids)
                return tweets
            finally:
                self.browser.close()
                self.headless = saved_headless


if __name__ == "__main__":
    # Test scraper
    from dotenv import load_dotenv
    load_dotenv()

    scraper = TwitterBookmarksScraper(
        browser_data_dir=os.getenv("BROWSER_DATA_DIR", "./browser_data")
    )

    tweets = scraper.run(
        username=os.getenv("TWITTER_USERNAME"),
        password=os.getenv("TWITTER_PASSWORD")
    )

    print(f"\nScraped {len(tweets)} total tweets")
    for tweet in tweets[:5]:
        print(f"- @{tweet.author_username}: {tweet.content[:50]}...")
