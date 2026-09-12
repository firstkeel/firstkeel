# Description

This project will be used to learn about copier, with real world examples.

[Copier Documentation](https://copier.readthedocs.io/en/stable/)
[Copier GitHub](https://github.com/copier-org/copier)
[Jinja Documentation](https://jinja.palletsprojects.com/en/stable/templates/)
[VS Code Plugin](https://github.com/samuelcolvin/jinjahtml-vscode)

# Thoughts
- [Tasks](https://copier.readthedocs.io/en/stable/configuring/#tasks) for running commands after the copy operation is complete.
    - For example to:
        - check if it's already a git repository
            - if not, run `git init`
        - run a script to run terraform init
- [Jinja Extensions](https://copier.readthedocs.io/en/stable/configuring/#jinja_extensions) for adding custom filters and tests.
    - For example to:
        - add a filter to slugify a string
        - add a test to check if a string is a valid email address

- # Projects in future?
- Generic Copier Template
    - Template to create a "Generic Copier Template" dev environment
    - This is your starting point?
- Python Package Copier Template
    - Template to create a "Python Package" dev environment
    - Use "Generic Copier Template" to create this base template
- Docker Image Copier Template
    - Template to create a "Docker Image" dev environment
    - Use "Generic Copier Template" to create this base template
- FastAPI Copier Template
    - Template to create a "FastAPI" dev environment
    - Use "Generic Copier Template" to create this base template
- Other examples:
    - Terraform Copier Template
    - Docker Image Copier Template
    - Kubernetes Copier Template
    - AWS Copier Template
    - Azure Copier Template
    - GCP Copier Template
