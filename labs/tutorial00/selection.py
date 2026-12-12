"""Small shared selectors for calibrated trial tables."""


def best_pass_then_score(frame, pass_column="meets_gl14_monthly", score_column="score"):
    """Return the row index of a passing trial with minimum score, if any.

    If no trial passes, return the lowest-score trial so callers can report the
    best available candidate and fail the lesson's acceptance check clearly.
    Ties retain the first row in the input order.
    """
    if frame.empty:
        raise ValueError("Cannot select a best trial from an empty table")
    passing = frame[frame[pass_column].astype(bool)]
    candidates = passing if not passing.empty else frame
    return candidates[score_column].idxmin()
