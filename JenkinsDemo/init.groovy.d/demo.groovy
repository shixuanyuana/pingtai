import jenkins.model.Jenkins
import hudson.model.*
import hudson.tasks.*
import hudson.security.ACL
import java.util.concurrent.TimeUnit
import jenkins.util.Timer
import jenkins.install.InstallState

def j = Jenkins.get()
if (!j.isUseSecurity()) {
    println 'Demo requires secured Jenkins'
    return
}
if (j.installState == InstallState.INITIAL_SECURITY_SETUP || j.installState == InstallState.NEW || j.installState == InstallState.INITIAL_PLUGINS_INSTALLING) {
    j.setInstallState(InstallState.INITIAL_SETUP_COMPLETED)
}
def root = j.rootDir.parentFile
def job = j.getItem('megashot-smoke')
if (!job) {
    job = j.createProject(FreeStyleProject,'megashot-smoke')
    job.addProperty(new ParametersDefinitionProperty(new StringParameterDefinition('REVISION','','GitHub main SHA')))
    job.buildersList.add(new BatchFile('@echo off\r\n"%CI_PYTHON%" "%CI_DEMO_ROOT%\\run_smoke.py"'))
    def archive = new ArtifactArchiver('report.html,summary.json')
    archive.setAllowEmptyArchive(false)
    job.publishersList.add(archive)
    job.setBuildDiscarder(new hudson.tasks.LogRotator(-1,30,-1,-1))
    job.save()
}
def cursor = new File(root,'last.sha')
def status = new File(root,'poll.log')
Timer.get().scheduleWithFixedDelay({
  try {
    def context = ACL.as2(ACL.SYSTEM2)
    try {
      if (job.isBuilding() || job.isInQueue() || job.isDisabled()) return
      def p = new ProcessBuilder(System.getenv('CI_PYTHON'),new File(root,'source.py').absolutePath).directory(root).redirectErrorStream(true).start()
      if (!p.waitFor(45, TimeUnit.SECONDS)) {p.destroyForcibly(); throw new IOException('poll timeout')}
      def sha = p.inputStream.text.trim()
      if (p.exitValue()!=0 || !(sha ==~ /[a-f0-9]{40}/)) throw new IOException('GitHub query failed')
      if (!cursor.exists() || cursor.text.trim()!=sha) {
        def params = new ParametersAction(new StringParameterValue('REVISION',sha))
        if (job.scheduleBuild2(0,new Cause.RemoteCause('127.0.0.1','GitHub main '+sha),params)!=null) cursor.text=sha
      }
      status.text = new Date().toString()+' main '+sha
    } finally { context.close() }
  } catch(Exception e) {status.text=new Date().toString()+' '+e.toString()}
} as Runnable, 10, 60, TimeUnit.SECONDS)
println 'Demo poll configured'
