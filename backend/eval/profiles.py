"""Synthetic learner profiles for the evaluation (written for this study, not real people).

Five levels / backgrounds so that the same role is evaluated for learners with different gaps.
"""

PROFILES = {
    "beginner_cs": {
        "education": "B.Tech Computer Science, final year",
        "hours_per_week": 10,
        "resume": (
            "Final year B.Tech CSE student. Comfortable with Python for coursework problems and small scripts. "
            "Completed an introductory SQL course. Built a static portfolio website with HTML and CSS. "
            "Uses Git and GitHub for team assignments. Basic knowledge of Java from the first-year programming course."
        ),
    },
    "web_intermediate": {
        "education": "B.Tech Information Technology, graduated 2025",
        "hours_per_week": 12,
        "resume": (
            "Junior developer with a six-month internship. Built a React and TypeScript dashboard backed by a Node.js "
            "and Express REST API with a PostgreSQL database. Writes JavaScript daily, uses Git branches and pull "
            "requests, and has deployed small apps with Docker. Familiar with HTML, CSS and basic unit testing with Jest."
        ),
    },
    "data_intermediate": {
        "education": "M.Sc. Statistics, graduated 2025",
        "hours_per_week": 10,
        "resume": (
            "Data analyst with coursework and two projects in Python. Uses pandas and NumPy for data cleaning, "
            "matplotlib for visualization and scikit-learn for regression and classification models. Writes SQL "
            "queries on PostgreSQL, knows statistics and hypothesis testing, and has used Jupyter notebooks and Git. "
            "No production deployment experience."
        ),
    },
    "ops_advanced": {
        "education": "B.E. Electronics and Communication, 3 years of work experience",
        "hours_per_week": 8,
        "resume": (
            "Systems engineer with three years of experience administering Linux servers. Writes Bash and Python "
            "automation scripts, manages networking and firewalls, and has deployed services with Docker and "
            "Kubernetes on AWS. Builds CI/CD pipelines with Jenkins and GitHub Actions, monitors services with "
            "Prometheus and Grafana, and uses Terraform for infrastructure as code."
        ),
    },
    "backend_beginner": {
        "education": "B.Sc. Computer Applications, graduated 2026",
        "hours_per_week": 6,
        "resume": (
            "Recent graduate looking for a first backend role. Writes Java for coursework and has used MySQL for "
            "database assignments (joins, indexes, normalisation). Built a small library-management REST API with "
            "Spring Boot and tested its endpoints with Postman. Uses Git and GitHub for personal projects. "
            "No internship, no cloud or container experience yet."
        ),
    },
}

# Pairs used for the ablation study (a subset of the full 6 x 4 matrix, one or two profiles per role).
ABLATION_PAIRS = [
    ("Data Scientist", "data_intermediate"), ("Data Scientist", "beginner_cs"),
    ("ML Engineer", "data_intermediate"), ("Data Engineer", "beginner_cs"),
    ("Full-Stack Developer", "web_intermediate"), ("Full-Stack Developer", "beginner_cs"),
    ("DevOps Engineer", "ops_advanced"), ("Cybersecurity Analyst", "beginner_cs"),
]
