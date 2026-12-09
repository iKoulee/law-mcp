from chunker_html import ArticleChunk


def test_article_embed_text_labels_the_unit_as_an_article() -> None:
    chunk = ArticleChunk(
        id="eidas_čl_1",
        number="1",
        heading="Předmět",
        text="Cílem tohoto nařízení je zajistit řádné fungování vnitřního trhu.",
        breadcrumb="KAPITOLA I OBECNÁ USTANOVENÍ",
        source="eidas_910_2014.html",
    )

    assert chunk.to_embed_text() == (
        "KAPITOLA I OBECNÁ USTANOVENÍ\n"
        "Článek 1 – Předmět\n"
        "Cílem tohoto nařízení je zajistit řádné fungování vnitřního trhu."
    )
