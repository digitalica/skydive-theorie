"""Database access for question selection and exam content."""

import random
from contextlib import closing

from quiz import distribute_question_counts, normalize_language, normalize_selected_topics


QUESTION_COLUMNS = (
    "questions.rowid AS id, questions.*, "
    "question_translations.language AS language, "
    "question_translations.question AS question, "
    "question_translations.true_answer AS true_answer, "
    "question_translations.false_answers AS false_answers, "
    "image_source.image_local_source AS image_local_source, "
    "image_source.image_original_source AS image_original_source"
)
QUESTION_SOURCE = (
    "questions JOIN question_translations "
    "ON question_translations.question_key = questions.\"Key\" "
    "AND question_translations.language = ? "
    "LEFT JOIN image_source ON image_source.image_key = questions.image_key"
)


class QuestionRepository:
    """Read quiz questions in the requested language."""

    def __init__(self, connection_factory):
        self._connection_factory = connection_factory

    def get_available_topics(self, level, language="NL"):
        with closing(self._connection_factory()) as conn:
            rows = conn.execute(
                f"""
                SELECT DISTINCT topic
                FROM {QUESTION_SOURCE}
                WHERE level = ? AND is_active = 1
                ORDER BY topic ASC
                """,
                (normalize_language(language), level),
            ).fetchall()
        return [row["topic"] for row in rows]

    def get_topic_counts_for_level(
        self, level, amount, selected_topics=None, language="NL"
    ):
        selected_topics = normalize_selected_topics(selected_topics)
        with closing(self._connection_factory()) as conn:
            topic_clause = ""
            topic_params = ()
            if selected_topics:
                placeholders = ", ".join("?" for _ in selected_topics)
                topic_clause = f" AND topic IN ({placeholders})"
                topic_params = tuple(selected_topics)
            topic_rows = conn.execute(
                f"""
                SELECT topic, subtopic, COUNT(*) AS c
                FROM {QUESTION_SOURCE}
                WHERE level = ?{topic_clause} AND is_active = 1
                GROUP BY topic, subtopic
                ORDER BY topic, subtopic
                """,
                (normalize_language(language), level, *topic_params),
            ).fetchall()

        available_by_topic = {}
        for row in topic_rows:
            available_by_topic.setdefault(row["topic"], {})[row["subtopic"]] = row["c"]
        return distribute_question_counts(available_by_topic, amount)

    def fetch_questions(self, level, amount, selected_topics=None, language="NL"):
        selected_topics = normalize_selected_topics(selected_topics)
        topic_counts, selected_total = self.get_topic_counts_for_level(
            level, amount, selected_topics, language
        )
        if selected_total == 0:
            return []

        with closing(self._connection_factory()) as conn:
            topic_names = list(topic_counts)
            placeholders = ", ".join("?" for _ in topic_names)
            rows = conn.execute(
                f"""
                SELECT {QUESTION_COLUMNS}
                FROM {QUESTION_SOURCE}
                WHERE questions.level = ?
                    AND questions.topic IN ({placeholders})
                    AND questions.is_active = 1
                """,
                (normalize_language(language), level, *topic_names),
            ).fetchall()

        rows_by_subtopic = {}
        for row in rows:
            key = (row["topic"], row["subtopic"])
            rows_by_subtopic.setdefault(key, []).append(row)

        selected_rows = []
        for topic, subtopic_counts in topic_counts.items():
            for subtopic, count in subtopic_counts.items():
                if count <= 0:
                    continue
                candidates = rows_by_subtopic.get((topic, subtopic), [])
                selected_rows.extend(random.sample(candidates, min(count, len(candidates))))
        random.shuffle(selected_rows)
        return selected_rows

    def fetch_questions_by_ids(self, level, question_ids, language="NL"):
        normalized_ids = [
            int(question_id) for question_id in question_ids if str(question_id).strip()
        ]
        if not normalized_ids:
            return []

        with closing(self._connection_factory()) as conn:
            placeholders = ", ".join("?" for _ in normalized_ids)
            rows = conn.execute(
                f"""
                SELECT {QUESTION_COLUMNS}
                FROM {QUESTION_SOURCE}
                WHERE questions.level = ?
                    AND questions.rowid IN ({placeholders})
                    AND questions.is_active = 1
                """,
                (normalize_language(language), level, *normalized_ids),
            ).fetchall()

        row_map = {int(row["id"]): row for row in rows}
        return [row_map[item] for item in normalized_ids if item in row_map]
