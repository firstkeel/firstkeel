# Shared Data Folder

Sample data shared between the host and the dev-container. This one is being double
mounted and is mainly used as an example. If you want to speed things up, move the
mounting of this shared resource to a dir that is not tracked by DevContainers UI nor
OneDrive. All you have to do is change `DATA_PATH_HOST` in the `.env` file to its
non-default location, which is this one.
