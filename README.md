LFS-Commander is a Python-based Terminal User Interface (TUI) designed to transform the Linux From Scratch (LFS) building process from a tedious manual task into a professional, automated engineering experience.
 Why LFS-Commander?

Building LFS is hard. One missed export or a compilation error can ruin hours of work. LFS-Commander manages the heavy lifting while keeping you in the driver’s seat.


     Snapshot & Rollback: Uses rsync --link-dest technology to create lightweight, hard-linked backups before every package build. Did the build fail? Roll back to the exact state before the error in seconds.

    Resource Optimizer: Automatically analyzes your host CPU core count and available RAM to calculate the safest and fastest make -j value.

     Smart Dependency Checker: Instantly scans your host system for LFS-required packages and minimum version requirements.

     Automated Chroot: Forget about manual mount --bind operations. Enter the chroot environment with virtual file systems (dev, proc, sys) mapped automatically with a single click.

    Live Logs: Monitor the entire compilation process through a dedicated, real-time log box within the TUI.

 Quick Start

# Clone the repository
git clone https://github.com/nazhickorkmaz/lfs-commander.git

# Navigate to the project directory
cd lfs-commander

# Install the required library
pip install textual

# Run the commander
python3 main.py
