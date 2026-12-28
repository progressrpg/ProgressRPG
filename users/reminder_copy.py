"""
Wording for reminder emails.

Each reminder uses one subject and one body, chosen at random and recorded on
its ReminderEmail row so they can be compared. IDs are permanent: to change
any wording, add a new entry with a new ID and remove the old one. Editing it
in place would mix the results of two different texts.

Tone: an open door. Never streaks, days since the last visit, missing anyone
or anything being lost.
"""

import random

SUBJECTS = {
    "s_village_here": "Your village is here when you want it",
    "s_one_tiny_thing": "One tiny thing, if you fancy it",
    "s_small_start": "A small start counts",
    "s_quiet_nudge": "A quiet nudge from Progress RPG",
}

BODIES = {
    "b_tiny_step": (
        "Is there one small thing you'd like to get moving today? Pick "
        "something tiny, start a timer, and see how it goes."
    ),
    "b_any_task": (
        "Washing up, one email, five minutes of tidying: it all counts. "
        "Start a timer on anything and your character moves forward with you."
    ),
    "b_get_support": (
        'Not sure where to begin? Open the timer and choose "Need support?". '
        "It helps you find a first step that feels manageable."
    ),
    "b_no_plan": (
        "You don't need a plan. Open the timer, name the first thing that "
        "comes to mind, and give it a few minutes."
    ),
}


def choose_variants(last_subject=None, last_body=None) -> tuple[str, str]:
    """Pick a subject and a body at random, avoiding the ones used last."""
    return (
        random.choice([key for key in SUBJECTS if key != last_subject]),
        random.choice([key for key in BODIES if key != last_body]),
    )
