"""Private pages must check access independently of sidebar visibility."""
import time
import streamlit as st


def allowed(user, owner):
    return bool(
        owner
        and user.get("email_verified") is True
        and str(user.get("email", "")).casefold() == owner.casefold()
        and float(user.get("exp") or 0) > time.time()
    )


def configured():
    try:
        return str(st.secrets.get("studio", {}).get("owner_email", "")).strip()
    except FileNotFoundError:
        return ""


def authorized():
    owner = configured()
    return bool(owner and st.user.is_logged_in and allowed(st.user, owner))


def register(pages):
    page = "pages/studio_admin.py" if authorized() else "pages/studio_public.py"
    pages["General"].append(
        st.Page(page, title="Instagram Content Studio", url_path="studio")
    )
    if not configured():
        return
    if st.user.is_logged_in:
        if st.sidebar.button("Sign out"):
            st.logout()
    elif st.sidebar.button("Owner sign in"):
        st.login()
