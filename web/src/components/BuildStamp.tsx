import { useMe } from "../api/hooks";
import { UNKNOWN_BUILD, useAppConfig } from "../config";

/** A full commit hash is shortened to 7 characters; tags such as "local" are shown as they are. */
function shortBuild(build: string): string {
  return /^[0-9a-f]{8,40}$/i.test(build) ? build.slice(0, 7) : build;
}

/** The commits of the running web and API images, shown small in the footer. */
export function BuildStamp() {
  const config = useAppConfig();
  const me = useMe();
  const web = config?.build ?? UNKNOWN_BUILD;
  const api = me.data?.build ?? UNKNOWN_BUILD;
  return (
    <p
      className="build-stamp"
      data-testid="build-stamp"
      title={`The commit each running image was built from. Web: ${web}. API: ${api}.`}
    >
      <span className="visually-hidden">Running builds: </span>
      web <code>{shortBuild(web)}</code> · api <code>{shortBuild(api)}</code>
    </p>
  );
}
