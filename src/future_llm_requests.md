# Future LLM Requests

## Question 1

Read all files inside `/workspace/src/copier-env-setup-blueprint` before you proceed with an answer.
This is the work dir that we'll be modifying so any of the questions refer to code and files inside this path!

Right now, Copiers question `docker_image_lock` lets the user choose between latest, version & digest. but the digest for all images is hard coded. please make it dynamic so that if digest is chosen then it triggers python code in `/workspace/src/copier-env-setup-blueprint/future_package` to fetch the latest digest.

`/workspace/src/copier-env-setup-blueprint/.devcontainer/Dockerfile`

## Question 2

Read all files inside `/workspace/src/copier-env-setup-blueprint` before you proceed with an answer.
This is the work dir that we'll be modifying so any of the questions refer to code and files inside this path!

If I understand correctly the file `package-lock.json.jinja` is the template used to generate the `package-lock.json` file, and any changes made on this file will inevitably affect the generated `package-lock.json` file.
