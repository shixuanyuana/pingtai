import jenkins.model.Jenkins
import hudson.model.*
import hudson.tasks.*
import hudson.security.ACL
import java.util.concurrent.TimeUnit
import jenkins.util.Timer
import jenkins.install.InstallState

def j = Jenkins.get()
if (!j.isUseSecurity()) return
if (j.installState == InstallState.INITIAL_SECURITY_SETUP) {
    j.setInstallState(InstallState.INITIAL_SETUP_COMPLETED)
}
j.setNumExecutors(1)
def job = j.getItem('cloud-smoke')
if (!job) {
    job = j.createProject(FreeStyleProject, 'cloud-smoke')
    job.buildersList.add(new Shell('exec /srv/megashot/venv/bin/python /srv/megashot/site/cloud_build.py'))
    def archive = new ArtifactArchiver('report.html,summary.json')
    archive.setAllowEmptyArchive(false)
    job.publishersList.add(archive)
    job.setBuildDiscarder(new hudson.tasks.LogRotator(-1,10,-1,-1))
    job.save()
}
def pending = new File('/srv/megashot/request')
def busy = new File('/srv/megashot/busy')
Timer.get().scheduleWithFixedDelay({
    def ctx = ACL.as2(ACL.SYSTEM2)
    try {
        if (!j.isQuietingDown() && !job.isBuilding() && !job.isInQueue()) {
            if (busy.exists() && busy.lastModified() < System.currentTimeMillis()-15000) busy.delete()
            if (!busy.exists() && pending.renameTo(busy)) {
                busy.setLastModified(System.currentTimeMillis())
                if (job.scheduleBuild2(0,new Cause.RemoteCause('127.0.0.1','Cloud manual smoke')) == null)
                    busy.renameTo(pending)
            }
        }
    } finally { ctx.close() }
} as Runnable, 5, 5, TimeUnit.SECONDS)
