def get_all_published_articles(storage_agent):
        try:
            resp = requests.get(
                storage_agent.base_rest_url,
                params={'is_published': 'true'},
                headers=storage_agent.get_headers(False),
                timeout=30,
            )
            if resp.status_code == 200:
                return resp.json()
            return []
        except Exception as e:
            print(f"[StorageAgent] Error getting all published articles: {e}")
            return []


def find_repeated_news_with_most_images(storage_agent):
    articles = get_all_published_articles(storage_agent)
    title_map = {}
    for article in articles:
        title = article.get('title', '').strip().lower()
        if not title:
            continue
        img_urls = []
        for field in ['image_url', 'og_image_url', 'thumbnail_url']:
            url = article.get(field)
            if url and url.strip():
                img_urls.append(url)
        img_count = len(img_urls)
        if title not in title_map:
            title_map[title] = []
        title_map[title].append((article, img_count))

    repeated = []
    for entries in title_map.values():
        if len(entries) > 1:
            best_entry = max(entries, key=lambda x: x[1])
            best_article, _ = best_entry
            repeated.append(best_article)

    return repeated