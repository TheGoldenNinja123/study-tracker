"""SQLite data layer for the study tracker.

Split by domain; this package re-exports every public function so
`import database as db` call sites keep working unchanged."""

from .core import (  # noqa: F401
    DB_PATH,
    get_conn,
    init_db,
    init_planner_table,
)
from .catalog import (  # noqa: F401
    get_units,
    create_unit,
    update_unit,
    delete_unit,
    create_subject,
    get_subjects,
    update_subject,
    delete_subject,
    create_topic,
    get_topics,
    update_topic,
    delete_topic,
    create_outcome,
    get_outcomes,
    get_all_outcomes,
    update_outcome,
    delete_outcome,
)
from .minor_topics import (  # noqa: F401
    FREE_BUCKET_NAME,
    get_or_create_free_outcome,
    get_free_minor_topics,
    save_minor_topics,
    get_minor_topics,
    delete_minor_topic,
    dedup_minor_topics,
    get_all_minor_topics,
    set_minor_topic_no_content,
    save_minor_topic_ratings,
)
from .sessions import (  # noqa: F401
    create_session,
    get_sessions,
    delete_session,
    create_question,
    get_questions_for_backfill,
    set_question_minor_topic,
    save_ratings,
    get_outcomes_for_rating,
    get_rating_status,
)
from .dashboard import (  # noqa: F401
    get_bloom_breakdown,
    get_due_for_review,
    get_outcome_mapping,
    get_minor_topic_progress,
    get_focus_planner_data,
    get_focused_brief_data,
)
from .briefs import (  # noqa: F401
    get_study_brief,
    get_today_brief,
)
from .planner import (  # noqa: F401
    save_planner_reflection,
    save_planner_topic_confidence,
    get_planner_reflection,
    get_today_quiz_accuracy,
)
from .notebooks import (  # noqa: F401
    get_notebooks,
    create_notebook,
    delete_notebook,
    get_notebook_sources,
    set_source_topics,
    get_source_topic_ids,
    get_unit_topics,
    get_minor_topics_for_topics,
    add_notebook_source,
    update_source_text,
    delete_notebook_source,
    get_notebook_source_texts,
    get_notebook_unit_id,
)
from .daily_focus import (  # noqa: F401
    get_daily_focus,
    has_daily_focus,
    set_daily_focus,
    check_daily_focus,
    record_activity,
    get_activity_calendar,
    get_activity_summary,
)
from .quiz_stats import (  # noqa: F401
    get_notebook_quiz_sessions,
    get_correct_question_texts,
    get_tested_minor_topic_names,
    get_previously_answered_questions,
    get_wrong_questions,
    get_bloom_accuracy_per_minor_topic,
    resolve_sources_for_minor_topics,
)
from .spaced_repetition import (  # noqa: F401
    schedule_after_session,
    get_due_reviews,
    get_review_schedule,
    backfill_topic_reviews,
    recompress_unit_reviews,
)
from .past_papers import (  # noqa: F401
    get_past_papers,
    add_past_paper,
    delete_past_paper,
    get_past_paper_examples,
)
from .wam import (  # noqa: F401
    init_wam_tables,
    get_wam_units,
    create_wam_unit,
    update_wam_unit,
    delete_wam_unit,
    create_wam_assessment,
    update_wam_assessment,
    delete_wam_assessment,
)
from .todos import (  # noqa: F401
    init_todo_table,
    get_todos,
    create_todo,
    set_todo_done,
    update_todo,
    delete_todo,
    clear_done_todos,
)
